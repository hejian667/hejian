using System;
using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

namespace Hejian
{
    public static class InfluxDbProcessControl
    {
        private const uint CreateNewConsole = 0x00000010;
        private const uint StartfUseShowWindow = 0x00000001;
        private const uint StartfUseStdHandles = 0x00000100;
        private const ushort SwHide = 0;
        private const uint GenericRead = 0x80000000;
        private const uint GenericWrite = 0x40000000;
        private const uint FileShareRead = 0x00000001;
        private const uint FileShareWrite = 0x00000002;
        private const uint CreateAlways = 2;
        private const uint OpenExisting = 3;
        private const uint FileAttributeNormal = 0x00000080;
        private const uint CtrlCEvent = 0;
        private const uint AttachParentProcess = 0xFFFFFFFF;

        [StructLayout(LayoutKind.Sequential)]
        private struct SecurityAttributes
        {
            public int Length;
            public IntPtr SecurityDescriptor;
            [MarshalAs(UnmanagedType.Bool)]
            public bool InheritHandle;
        }

        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        private struct StartupInfo
        {
            public int Size;
            public string Reserved;
            public string Desktop;
            public string Title;
            public uint X;
            public uint Y;
            public uint XSize;
            public uint YSize;
            public uint XCountChars;
            public uint YCountChars;
            public uint FillAttribute;
            public uint Flags;
            public ushort ShowWindow;
            public ushort Reserved2Length;
            public IntPtr Reserved2;
            public IntPtr StandardInput;
            public IntPtr StandardOutput;
            public IntPtr StandardError;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct ProcessInformation
        {
            public IntPtr Process;
            public IntPtr Thread;
            public uint ProcessId;
            public uint ThreadId;
        }

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern IntPtr CreateFile(
            string fileName,
            uint desiredAccess,
            uint shareMode,
            ref SecurityAttributes securityAttributes,
            uint creationDisposition,
            uint flagsAndAttributes,
            IntPtr templateFile);

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool CreateProcess(
            string applicationName,
            StringBuilder commandLine,
            IntPtr processAttributes,
            IntPtr threadAttributes,
            [MarshalAs(UnmanagedType.Bool)] bool inheritHandles,
            uint creationFlags,
            IntPtr environment,
            string currentDirectory,
            ref StartupInfo startupInfo,
            out ProcessInformation processInformation);

        [DllImport("kernel32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool CloseHandle(IntPtr handle);

        [DllImport("kernel32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool FreeConsole();

        [DllImport("kernel32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool AttachConsole(uint processId);

        [DllImport("kernel32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool SetConsoleCtrlHandler(IntPtr handler, bool add);

        [DllImport("kernel32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool GenerateConsoleCtrlEvent(uint controlEvent, uint processGroupId);

        public static int Start(
            string executable,
            string arguments,
            string workingDirectory,
            string standardOutputPath,
            string standardErrorPath)
        {
            SecurityAttributes attributes = new SecurityAttributes
            {
                Length = Marshal.SizeOf(typeof(SecurityAttributes)),
                InheritHandle = true
            };

            IntPtr standardInput = CreateFile(
                "NUL", GenericRead, FileShareRead | FileShareWrite,
                ref attributes, OpenExisting, FileAttributeNormal, IntPtr.Zero);
            IntPtr standardOutput = CreateFile(
                standardOutputPath, GenericWrite, FileShareRead | FileShareWrite,
                ref attributes, CreateAlways, FileAttributeNormal, IntPtr.Zero);
            IntPtr standardError = CreateFile(
                standardErrorPath, GenericWrite, FileShareRead | FileShareWrite,
                ref attributes, CreateAlways, FileAttributeNormal, IntPtr.Zero);

            try
            {
                if (standardInput == new IntPtr(-1) ||
                    standardOutput == new IntPtr(-1) ||
                    standardError == new IntPtr(-1))
                {
                    throw new Win32Exception(Marshal.GetLastWin32Error());
                }

                StartupInfo startupInfo = new StartupInfo
                {
                    Size = Marshal.SizeOf(typeof(StartupInfo)),
                    Flags = StartfUseShowWindow | StartfUseStdHandles,
                    ShowWindow = SwHide,
                    StandardInput = standardInput,
                    StandardOutput = standardOutput,
                    StandardError = standardError
                };
                ProcessInformation processInformation;
                string fullCommandLine = "\"" + executable + "\" " + arguments;
                if (!CreateProcess(
                    executable,
                    new StringBuilder(fullCommandLine),
                    IntPtr.Zero,
                    IntPtr.Zero,
                    true,
                    CreateNewConsole,
                    IntPtr.Zero,
                    workingDirectory,
                    ref startupInfo,
                    out processInformation))
                {
                    throw new Win32Exception(Marshal.GetLastWin32Error());
                }

                CloseHandle(processInformation.Thread);
                CloseHandle(processInformation.Process);
                return checked((int)processInformation.ProcessId);
            }
            finally
            {
                CloseHandle(standardInput);
                CloseHandle(standardOutput);
                CloseHandle(standardError);
            }
        }

        public static bool RequestStop(int processId)
        {
            FreeConsole();
            if (!AttachConsole(checked((uint)processId)))
            {
                return false;
            }

            try
            {
                if (!SetConsoleCtrlHandler(IntPtr.Zero, true))
                {
                    throw new Win32Exception(Marshal.GetLastWin32Error());
                }
                return GenerateConsoleCtrlEvent(CtrlCEvent, 0);
            }
            finally
            {
                FreeConsole();
                SetConsoleCtrlHandler(IntPtr.Zero, false);
                AttachConsole(AttachParentProcess);
            }
        }
    }
}
