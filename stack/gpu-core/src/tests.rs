use super::*;

#[test]
fn a_launch_over_items_rounds_up_to_whole_blocks() {
    let launch = Launch::over(1000, 256).unwrap();
    assert_eq!((launch.grid, launch.block, launch.shared_bytes), (Dim3::line(4), Dim3::line(256), 0));
    assert_eq!(Launch::over(256, 256).unwrap().grid, Dim3::line(1));
    assert_eq!(Launch::over(u32::MAX, 1024).unwrap().grid, Dim3::line(4_194_304));
    // 4_294_968 blocks of 1000 threads are 704 threads more than 32 bits can number.
    assert_eq!(Launch::over(u32::MAX, 1000), None);
    assert_eq!(Launch::over(0, 256), None);
    assert_eq!(Launch::over(10, 0), None);
    assert_eq!(Launch::over(10, 1025), None);
}

#[test]
fn a_launch_is_checked() {
    let mut launch = Launch { grid: Dim3::plane(2, 3), block: Dim3::plane(32, 32), shared_bytes: 16 };
    assert_eq!(launch.check(), Ok(()));
    launch.block = Dim3::plane(32, 33);
    assert_eq!(launch.check(), Err(LaunchError::BlockTooLarge));
    launch.block = Dim3 { x: 1, y: 1, z: 65 };
    assert_eq!(launch.check(), Err(LaunchError::BlockTooLarge));
    launch.block = Dim3 { x: u32::MAX, y: u32::MAX, z: u32::MAX };
    assert_eq!(launch.check(), Err(LaunchError::BlockTooLarge));
    launch.block = Dim3::line(0);
    assert_eq!(launch.check(), Err(LaunchError::Empty));
    launch.block = Dim3::line(1);
    launch.grid.z = 0;
    assert_eq!(launch.check(), Err(LaunchError::Empty));
}

const MODULE: &str = "
// .visible .entry add(.param .f64 not_this_one)
// (a quote in a comment, such as this \", opens no string)
.version 8.0
.visible .entry add_more(.param .u32 p) { ret; }
.visible .entry add$wide(.param .u64 p) { ret; }
/* .entry add( */
.visible .entry add(
    .param .u64 add_param_0,
    .param .s16 add_param_1, // .param .u32 nor_this
    .param .f32 add_param_2
)
{ ret; }
.entry nothing { ret; }
.entry empty() { ret; }
.entry apart (.param .u32 p) { ret; }
.entry array(.param .align 4 .b8 p[16]) { ret; }
.entry bytes(.param .b8 p[16]) { ret; }
.entry three(.param .u32 p<3>) { ret; }
.entry other(.reg .u32 p) { ret; }
.entry open(.param .u32 p
";

#[test]
fn a_kernels_parameters_are_those_of_its_entry() {
    let add = [Param::Bits(64), Param::Bits(16), Param::F32];
    assert_eq!(kernel_parameters(MODULE, "add"), Some(add.to_vec()));
    assert_eq!(kernel_parameters(MODULE, "add_more"), Some(vec![Param::Bits(32)]));
    assert_eq!(kernel_parameters(MODULE, "add$wide"), Some(vec![Param::Bits(64)]));
    assert_eq!(kernel_parameters(MODULE, "nothing"), Some(Vec::new()));
    assert_eq!(kernel_parameters(MODULE, "empty"), Some(Vec::new()));
    // A list is one also when a blank comes before it.
    assert_eq!(kernel_parameters(MODULE, "apart"), Some(vec![Param::Bits(32)]));
    assert_eq!(kernel_parameters(MODULE, "array"), None);
    assert_eq!(kernel_parameters(MODULE, "bytes"), None);
    // `p<3>` is short for `p0`, `p1` and `p2`.
    assert_eq!(kernel_parameters(MODULE, "three"), None);
    assert_eq!(kernel_parameters(MODULE, "other"), None);
    assert_eq!(kernel_parameters(MODULE, "open"), None);
    assert_eq!(kernel_parameters(MODULE, "ad"), None);
}

/// The parameters of `add` in a module of a version that has them in a list.
fn parameters_of_add(module: &str) -> Option<Vec<Param>> {
    kernel_parameters(&format!(".version 8.0\n{module}"), "add")
}

#[test]
fn each_type_of_a_number_is_read_as_what_it_is() {
    let of = |kind: &str| parameters_of_add(&format!(".entry add(.param {kind} a) {{ ret; }}\n"));
    for bits in [8, 16, 32, 64] {
        for kind in ["b", "u", "s"] {
            assert_eq!(of(&format!(".{kind}{bits}")), Some(vec![Param::Bits(bits)]), ".{kind}{bits}");
        }
    }
    assert_eq!(of(".f32"), Some(vec![Param::F32]));
    assert_eq!(of(".f64"), Some(vec![Param::F64]));
    // No argument has one of these.
    assert_eq!(of(".f16"), None);
    assert_eq!(of(".v2 .f32"), None);
}

#[test]
fn a_module_before_version_1_4_gives_no_parameters() {
    // Its kernels declare them in their body, so a list that is empty or missing doesn't say that they take none.
    let old = ".version 1.3\n.entry add\n{\n    .param .u32 a;\n    .param .u32 b;\n    exit;\n}\n";
    assert_eq!(kernel_parameters(old, "add"), None);
    let of = |version: &str| kernel_parameters(&format!("{version}\n.entry add(.param .u64 a) {{ ret; }}\n"), "add");
    for version in ["1.4", "1.5", "2.0", "8.5", "9.0", "10.1"] {
        assert_eq!(of(&format!(".version {version}")), Some(vec![Param::Bits(64)]), "{version}");
    }
    // `1.30` and `1.04` are no versions, and which one the driver takes them for isn't known.
    for version in ["0.9", "1.0", "1.3", "01.3", "1.30", "1.04", "1", "8", "8.", ".0", "x.0", "8.x", ""] {
        assert_eq!(of(&format!(".version {version}")), None, "{version}");
    }
    // A module begins with its version: one that comes later, or in a comment, is none.
    assert_eq!(of("/* the first line */ .version 8.0"), Some(vec![Param::Bits(64)]));
    for start in ["", "// .version 8.0", ".target sm_80\n.version 8.0", ".file 1 \".version 8.0\"", ".versions 8.0"] {
        assert_eq!(of(start), None, "{start}");
    }
}

#[test]
fn arguments_have_to_match_the_parameters() {
    let declared = [Param::Bits(64), Param::F32];
    assert_eq!(check(&declared, &[Arg::U64(1), Arg::F32(2.0)]), Ok(()));
    assert_eq!(check(&declared, &[Arg::I64(-1), Arg::F32(2.0)]), Ok(()));
    assert_eq!(check(&declared, &[Arg::U64(1)]), Err(ArgError::Count { declared: 2, given: 1 }));
    assert_eq!(check(&declared, &[Arg::U64(1), Arg::U32(2)]), Err(ArgError::Type { at: 1, declared: Param::F32 }));
    let wide = Err(ArgError::Type { at: 0, declared: Param::Bits(64) });
    assert_eq!(check(&declared, &[Arg::U32(1), Arg::F32(2.0)]), wide);
}

#[test]
fn an_arguments_bytes_start_with_its_value() {
    assert_eq!(Arg::U32(0x0403_0201).bytes(), [1, 2, 3, 4, 0, 0, 0, 0]);
    assert_eq!(Arg::I8(-1).bytes()[0], 0xFF);
    assert_eq!(Arg::Bool(true).bytes()[0], 1);
    assert_eq!(Arg::F32(1.0).bytes()[..4], 1.0f32.to_le_bytes());
    assert_eq!(Arg::F64(-2.5).bytes(), (-2.5f64).to_le_bytes());
}

#[test]
fn text_in_a_string_or_behind_the_preprocessor_is_no_declaration() {
    let spoofed = "
.file 1 \"x .entry add(.param .u32 a) // /*\"
.visible .entry add(.param .u64 a) { ret; }
";
    assert_eq!(parameters_of_add(spoofed), Some(vec![Param::Bits(64)]));
    let hidden = "#if 0\n.entry add(.param .u32 a) { ret; }\n#endif\n.entry add(.param .u64 a) { ret; }\n";
    assert_eq!(parameters_of_add(hidden), None);
    // The preprocessor takes blanks before a `#`.
    assert_eq!(parameters_of_add(&hidden.replace('#', " \t#")), None);
    // A comment ends before the end of its line, so a `#` on the next one still begins that.
    let defined = ".target sm_80 // for nvcc\n#define add other\n.entry add(.param .u32 a) { ret; }\n";
    assert_eq!(parameters_of_add(defined), None);
    // A reader that takes no escape ends the first string early, and sees other text than this one.
    let escaped = ".file 1 \"a\\\" .file 2 \" .entry add(.param .u32 a) \"\n.entry add(.param .u64 a) { ret; }\n";
    assert_eq!(parameters_of_add(escaped), None);
    // Here both find each string closed on its line: one sees the first entry, and the other the second.
    let closed = ".file 1 \"a\\\" .entry add(.param .u32 a) { ret; } // \"\n.entry add(.param .u64 a) { ret; }\n";
    assert_eq!(parameters_of_add(closed), None);
    // Every reader ends this one at its last quote: the `\` before it is escaped itself.
    let whole = ".file 1 \"a\\\\\"\n.entry add(.param .u64 a) { ret; }\n";
    assert_eq!(parameters_of_add(whole), Some(vec![Param::Bits(64)]));
}

#[test]
fn a_comment_is_a_blank_and_one_with_no_end_hides_the_rest() {
    let between = ".entry/**/add(.param/* the sum */.u64 a) { ret; }\n";
    assert_eq!(parameters_of_add(between), Some(vec![Param::Bits(64)]));
    assert_eq!(parameters_of_add("/* .entry add(.param .u32 a) { ret; }\n"), None);
}

#[test]
fn a_string_with_no_closing_quote_on_its_line_gives_no_parameters() {
    // A reader that ends the string with its line sees only the first of these, and one that lets it run on only
    // the second.
    let open = ".file 1 \"x\n.entry add(.param .u32 a) { ret; } /*\"\n.entry add(.param .u64 a) { ret; } // */\n";
    assert_eq!(parameters_of_add(open), None);
    // No quote follows this one, and nothing at all the next.
    assert_eq!(parameters_of_add(".file 1 \"x\n.entry add(.param .u64 a) { ret; }\n"), None);
    assert_eq!(parameters_of_add(".entry add(.param .u64 a) { ret; }\n.file 1 \"x"), None);
    // A `\` that escapes the end of the line doesn't close it either.
    assert_eq!(parameters_of_add(".file 1 \"x\\\n\"\n.entry add(.param .u64 a) { ret; }\n"), None);
}
