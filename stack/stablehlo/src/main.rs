//! Writes a few modules as StableHLO text, each with its arguments and the value of the reference
//! evaluator, so that `run.py` can compile them with XLA and compare: `stablehlo OUT_DIR`.

use std::fs;
use std::path::Path;

use stablehlo::emit::emit_module;
use stablehlo::eval::{eval_module, TensorValue};
use stablehlo::ir::*;

fn f32s(shape: &[usize]) -> TensorType {
    TensorType::new(shape.to_vec(), ElemType::F32)
}

fn numbers<T: ToString>(values: &[T]) -> String {
    let text: Vec<String> = values.iter().map(ToString::to_string).collect();
    format!("[{}]", text.join(","))
}

fn tensor(shape: &[usize], values: &[f64]) -> String {
    format!("{{\"shape\":{},\"values\":{}}}", numbers(shape), numbers(values))
}

/// `build` gets one parameter for each argument and returns the result.
fn case(
    dir: &Path,
    name: &str,
    args: &[(&[usize], &[f32])],
    build: impl FnOnce(&mut Builder, &[ValueId]) -> ValueId,
) -> Result<(), Box<dyn std::error::Error>> {
    let mut b = Builder::new(name, "main");
    let params: Vec<ValueId> = args.iter().map(|(shape, _)| b.param(f32s(shape))).collect();
    let out = build(&mut b, &params);
    let module = b.build(out)?;
    let mut values = Vec::new();
    let mut inputs = Vec::new();
    for (shape, data) in args {
        values.push(TensorValue::f32(shape.to_vec(), data.to_vec())?);
        let wide: Vec<f64> = data.iter().map(|&v| f64::from(v)).collect();
        inputs.push(tensor(shape, &wide));
    }
    let want = eval_module(&module, &values)?;
    let json = format!(
        "{{\"args\":[{}],\"want\":{}}}\n",
        inputs.join(","),
        tensor(&want.ty.shape, want.as_floats()?)
    );
    fs::write(dir.join(format!("{name}.mlir")), emit_module(&module)?)?;
    fs::write(dir.join(format!("{name}.json")), json)?;
    Ok(())
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let out = std::env::args().nth(1).ok_or("usage: stablehlo OUT_DIR")?;
    let dir = Path::new(&out);
    fs::create_dir_all(dir)?;

    let m23: (&[usize], &[f32]) = (&[2, 3], &[1.0, -2.0, 3.0, 4.0, 0.5, -6.0]);
    let m32: (&[usize], &[f32]) = (&[3, 2], &[7.0, 8.0, 9.0, 10.0, 11.0, 12.0]);

    case(dir, "matmul", &[m23, m32], |b, p| b.matmul(p[0], p[1]))?;

    case(dir, "squared_relu", &[m23, m23], |b, p| {
        let zero = b.constant_splat_f32(0.0, vec![2, 3]);
        let sum = b.add(p[0], p[1]);
        let relu = b.maximum(sum, zero);
        b.multiply(relu, relu)
    })?;

    case(dir, "softmax", &[m23], |b, p| {
        let e = b.exponential(p[0]);
        let zero = b.constant(ConstantValue::SplatF64(0.0), TensorType::scalar(ElemType::F32));
        let total = b.reduce(e, zero, vec![1], ReduceOp::Add);
        let spread = b.broadcast_in_dim(total, vec![2, 3], vec![0]);
        b.divide(e, spread)
    })?;

    case(dir, "shapes", &[m23], |b, p| {
        let t = b.transpose(p[0], vec![1, 0]);
        let r = b.reshape(t, vec![2, 3]);
        let joined = b.concatenate(vec![r, p[0]], 0);
        b.slice(joined, vec![1, 0], vec![4, 3], vec![2, 2])
    })?;

    case(dir, "choose", &[m23, m23], |b, p| {
        let n = b.negate(p[1]);
        let less = b.compare(p[0], n, CompareDir::Lt, CompareType::TotalOrder);
        let low = b.minimum(p[0], p[1]);
        let diff = b.subtract(p[0], p[1]);
        b.select(less, low, diff)
    })?;

    case(dir, "functions", &[(&[4], &[0.25, 1.0, 2.0, 10.0])], |b, p| {
        let l = b.log(p[0]);
        let t = b.tanh(l);
        let wide = b.convert(t, ElemType::F64);
        b.convert(wide, ElemType::F32)
    })?;

    Ok(())
}
