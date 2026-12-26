// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

// Read one script from `wasm-tools json-from-wast` on stdin. Its modules are in DIR.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const dir = process.argv[2];
const { source_filename: source, commands } = JSON.parse(readFileSync(0, "utf8"));
const compile = (file) => new WebAssembly.Module(readFileSync(`${dir}/${file}`));

// wasm-tools writes the bits of a float, including the payload of a NaN.
const bits = new DataView(new ArrayBuffer(8));
function scalar({ type, value }) {
    switch (type) {
        case "i32": return Number(value);
        case "i64": return BigInt(value);
        case "f32":
            bits.setUint32(0, Number(value));
            return bits.getFloat32(0);
        case "f64":
            bits.setBigUint64(0, BigInt(value));
            return bits.getFloat64(0);
        default: assert.fail(`unsupported scalar: ${type}`);
    }
}

// See bridge.wat. The fourth slot holds the expected bytes, outside the arguments and result.
const bridge = new WebAssembly.Instance(compile("bridge.wasm")).exports;
const memory = bridge.memory.buffer;
const lanes = {
    i8: new Int8Array(memory),
    i16: new Int16Array(memory),
    i32: new Int32Array(memory),
    f32: new Uint32Array(memory),
};
const result = new Uint8Array(memory, 0, 16);
const wanted = new Uint8Array(memory, 48, 16);

function put({ type, lane_type, value }, slot) {
    assert.equal(type, "v128");
    const view = lanes[lane_type];
    assert.ok(view, `unsupported lane: ${lane_type}`);
    assert.equal(value.length * view.BYTES_PER_ELEMENT, 16);
    assert.ok(value.every((n) => Number.isInteger(Number(n))), "expected lane bits");
    view.set(value, slot * value.length);
}

let exports;
function invoke({ type, module, field, args }, resultType) {
    assert.equal(type, "invoke");
    assert.equal(module, undefined, "named modules are not supported");
    const fn = exports[field];
    if (resultType === "f32" || resultType === "f64") {
        assert.equal(args.length, 1);
        assert.equal(args[0].type, "i64");
        bridge.functions.set(0, fn);
        return bridge[resultType](scalar(args[0]));
    }
    if (args[0]?.type !== "v128") return fn(...args.map(scalar));
    bridge.functions.set(0, fn);
    args.forEach(put);
    bridge[args.length]();
    return result;
}

function checkReturn(actual, expected) {
    if (expected.length === 0) return assert.equal(actual, undefined);
    assert.equal(expected.length, 1);
    const [answer] = expected;
    if (answer.type === "v128") {
        put(answer, 3);
        assert.deepEqual(actual, wanted);
    } else if (answer.type === "f32") {
        assert.equal(actual >>> 0, Number(answer.value));
    } else if (answer.type === "f64") {
        assert.equal(BigInt.asUintN(64, actual), BigInt(answer.value));
    } else {
        assert.equal(actual, scalar(answer));
    }
}

let checks = 0;
for (const command of commands) {
    const { type, action, filename, text } = command;
    try {
        switch (type) {
            case "module":
                exports = new WebAssembly.Instance(compile(filename)).exports;
                continue;
            case "action":
                invoke(action);
                continue;
            case "assert_return":
                checkReturn(invoke(action, command.expected[0]?.type), command.expected);
                break;
            case "assert_trap":
                assert.match(text, /^out of bounds( memory access)?$/);
                assert.throws(() => invoke(action), (error) =>
                    error instanceof WebAssembly.RuntimeError && error.message === "memory access out of bounds");
                break;
            case "assert_invalid":
                assert.equal(text, "type mismatch");
                assert.throws(() => compile(filename), (error) => error instanceof WebAssembly.CompileError &&
                    /expected type|not enough arguments on the stack/.test(error.message));
                break;
            default: assert.fail(`unsupported directive: ${type}`);
        }
        checks += 1;
    } catch (error) {
        throw new Error(`${source}:${command.line}: ${type} ${action?.field ?? filename ?? ""}`, { cause: error });
    }
}
assert.ok(checks > 0, `${source}: no assertions`);
console.log(`Node: ${source}: ${checks} assertions`);
