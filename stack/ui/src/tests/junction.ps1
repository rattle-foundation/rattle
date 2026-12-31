# For the tests on Windows: makes an empty folder a junction where it stands, or a plain folder again
# (no -Target). `mklink /J` only makes a new one.
# https://learn.microsoft.com/en-us/windows-hardware/drivers/ifs/fsctl-set-reparse-point
param([string]$Folder, [string]$Target)
$ErrorActionPreference = 'Stop'
Add-Type -TypeDefinition @'
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Text;
using Microsoft.Win32.SafeHandles;
public static class Point {
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern SafeFileHandle CreateFileW(string name, uint access, uint share, IntPtr security, uint disposition, uint flags, IntPtr template);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool DeviceIoControl(SafeFileHandle file, uint code, byte[] input, int length, IntPtr output, int size, out int got, IntPtr overlapped);
    public static void Set(string folder, string target) {
        using (var held = CreateFileW(folder, 0x40000000, 7, IntPtr.Zero, 3, 0x02200000, IntPtr.Zero)) {
            if (held.IsInvalid) throw new Win32Exception();
            byte[] data;
            uint code;
            if (target == "") {
                code = 0x900AC;
                data = new byte[8];
            } else {
                code = 0x900A4;
                byte[] name = Encoding.Unicode.GetBytes(@"\??\" + target);
                data = new byte[16 + name.Length + 4];
                BitConverter.GetBytes((ushort)(data.Length - 8)).CopyTo(data, 4);
                BitConverter.GetBytes((ushort)name.Length).CopyTo(data, 10);
                BitConverter.GetBytes((ushort)(name.Length + 2)).CopyTo(data, 12);
                name.CopyTo(data, 16);
            }
            BitConverter.GetBytes(0xA0000003u).CopyTo(data, 0);
            int got;
            if (!DeviceIoControl(held, code, data, data.Length, IntPtr.Zero, 0, out got, IntPtr.Zero)) throw new Win32Exception();
        }
    }
}
'@
[Point]::Set($Folder, $Target)
