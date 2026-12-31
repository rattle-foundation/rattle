#![crate_name = "crate_attributes"]
#![crate_type = "bin"]
#![debugger_visualizer(gdb_script_file = "printer.py")]
//! Crate attributes that change nothing about what a program does.

fn main() {
    println!("runs");
}
