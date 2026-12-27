// Reads the live state of the virtual controllers (vJoy) that Bind Studio feeds.
// Read only: nothing in this program sends input, and it never opens the game.
using System;
using System.Collections.Generic;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;
using Microsoft.Win32.SafeHandles;

namespace BindStudio
{
    public class VirtualSticks
    {
        [StructLayout(LayoutKind.Sequential)]
        struct InterfaceData { public int size; public Guid guid; public int flags; public IntPtr reserved; }

        [StructLayout(LayoutKind.Sequential)]
        struct Attributes { public int size; public ushort vid, pid, version; }

        [StructLayout(LayoutKind.Sequential)]
        struct Caps
        {
            public ushort usage, page, inputLength, outputLength, featureLength;
            [MarshalAs(UnmanagedType.ByValArray, SizeConst = 17)] public ushort[] reserved;
            public ushort nodes, inputButtons, inputValues, inputIndices, outputButtons, outputValues, outputIndices, featureButtons, featureValues, featureIndices;
        }

        [DllImport("hid.dll")] static extern void HidD_GetHidGuid(out Guid g);
        [DllImport("hid.dll")] static extern bool HidD_GetAttributes(SafeFileHandle h, ref Attributes a);
        [DllImport("hid.dll")] static extern bool HidD_GetPreparsedData(SafeFileHandle h, out IntPtr p);
        [DllImport("hid.dll")] static extern bool HidD_FreePreparsedData(IntPtr p);
        [DllImport("hid.dll")] static extern bool HidD_SetNumInputBuffers(SafeFileHandle h, int n);
        [DllImport("hid.dll")] static extern int HidP_GetCaps(IntPtr p, out Caps c);
        [DllImport("hid.dll")] static extern int HidP_GetUsages(int type, ushort page, ushort link, [Out] ushort[] list, ref int length, IntPtr p, byte[] report, int reportLength);
        [DllImport("hid.dll")] static extern int HidP_GetUsageValue(int type, ushort page, ushort link, ushort usage, out uint value, IntPtr p, byte[] report, int reportLength);
        [DllImport("setupapi.dll", CharSet = CharSet.Unicode)] static extern IntPtr SetupDiGetClassDevs(ref Guid g, IntPtr enumerator, IntPtr window, int flags);
        [DllImport("setupapi.dll")] static extern bool SetupDiEnumDeviceInterfaces(IntPtr set, IntPtr device, ref Guid g, int index, ref InterfaceData data);
        [DllImport("setupapi.dll", CharSet = CharSet.Unicode)] static extern bool SetupDiGetDeviceInterfaceDetail(IntPtr set, ref InterfaceData data, IntPtr detail, int size, out int needed, IntPtr device);
        [DllImport("setupapi.dll")] static extern bool SetupDiDestroyDeviceInfoList(IntPtr set);
        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)] static extern SafeFileHandle CreateFile(string name, uint access, int share, IntPtr security, int creation, uint flags, IntPtr template);

        const int Success = 0x110000;

        class Device
        {
            public IntPtr preparsed;
            public int length;
            public SafeFileHandle handle;
            public volatile byte[] last;
            public volatile bool alive = true;
        }

        readonly Dictionary<int, Device> byId = new Dictionary<int, Device>();
        readonly List<Device> open = new List<Device>();
        volatile bool stop;

        static readonly Dictionary<string, ushort> AxisUsage = new Dictionary<string, ushort> {
            { "x", 0x30 }, { "y", 0x31 }, { "z", 0x32 }, { "rotx", 0x33 }, { "roty", 0x34 }, { "rotz", 0x35 }, { "slider1", 0x36 }, { "slider2", 0x37 } };

        /// Finds every vJoy device and starts reading it. Returns how many there are.
        public int Open()
        {
            Guid guid;
            HidD_GetHidGuid(out guid);
            IntPtr set = SetupDiGetClassDevs(ref guid, IntPtr.Zero, IntPtr.Zero, 0x12);
            for (int i = 0; ; i++)
            {
                var data = new InterfaceData();
                data.size = Marshal.SizeOf(typeof(InterfaceData));
                if (!SetupDiEnumDeviceInterfaces(set, IntPtr.Zero, ref guid, i, ref data)) break;
                string path = PathOf(set, data);
                if (path != null && IsVJoy(path)) Start(path);
            }
            SetupDiDestroyDeviceInfoList(set);
            return open.Count;
        }

        static string PathOf(IntPtr set, InterfaceData data)
        {
            int needed;
            SetupDiGetDeviceInterfaceDetail(set, ref data, IntPtr.Zero, 0, out needed, IntPtr.Zero);
            IntPtr buffer = Marshal.AllocHGlobal(needed);
            try
            {
                Marshal.WriteInt32(buffer, IntPtr.Size == 8 ? 8 : 6);
                return SetupDiGetDeviceInterfaceDetail(set, ref data, buffer, needed, out needed, IntPtr.Zero) ? Marshal.PtrToStringUni(new IntPtr(buffer.ToInt64() + 4)) : null;
            }
            finally { Marshal.FreeHGlobal(buffer); }
        }

        static bool IsVJoy(string path)
        {
            using (SafeFileHandle h = CreateFile(path, 0, 3, IntPtr.Zero, 3, 0, IntPtr.Zero))
            {
                if (h.IsInvalid) return false;
                var a = new Attributes();
                a.size = Marshal.SizeOf(typeof(Attributes));
                return HidD_GetAttributes(h, ref a) && a.vid == 0x1234 && a.pid == 0xBEAD;
            }
        }

        void Start(string path)
        {
            SafeFileHandle h = CreateFile(path, 0x80000000, 3, IntPtr.Zero, 3, 0, IntPtr.Zero);
            IntPtr preparsed;
            if (h.IsInvalid) return;
            if (!HidD_GetPreparsedData(h, out preparsed)) { h.Close(); return; }
            Caps caps;
            HidP_GetCaps(preparsed, out caps);
            if (caps.page != 1 || (caps.usage != 4 && caps.usage != 5)) { HidD_FreePreparsedData(preparsed); h.Close(); return; }
            HidD_SetNumInputBuffers(h, 2);   // keep only the newest state, so the unhurried reading below is never behind
            var device = new Device { preparsed = preparsed, length = caps.inputLength, handle = h };
            open.Add(device);
            var thread = new Thread(delegate() { Read(device); });
            thread.IsBackground = true;
            thread.Start();
        }

        void Read(Device d)
        {
            try
            {
                using (var stream = new FileStream(d.handle, FileAccess.Read, 1, false))
                    while (!stop)
                    {
                        var report = new byte[d.length];
                        if (stream.Read(report, 0, report.Length) <= 0) break;
                        d.last = report;
                        lock (byId) byId[report[0]] = d;   // the first byte is the vJoy device id
                        Thread.Sleep(8);                   // vJoy repeats itself thousands of times a second; about 100 is plenty
                    }
            }
            catch (Exception) { }
            d.alive = false;
        }

        public void Close() { stop = true; }

        public bool Lost
        {
            get { foreach (Device d in open) if (!d.alive) return true; return open.Count == 0; }
        }

        Device Get(int id)
        {
            Device d;
            lock (byId) return byId.TryGetValue(id, out d) && d.alive ? d : null;
        }

        /// What one virtual controller is doing right now, or null when it is not there.
        public StickState State(int id)
        {
            Device d = Get(id);
            if (d == null) return null;
            byte[] report = d.last;
            var state = new StickState();
            var list = new ushort[128];
            int n = list.Length;
            if (HidP_GetUsages(0, 9, 0, list, ref n, d.preparsed, report, d.length) == Success)
                for (int i = 0; i < n; i++) state.Pressed.Add("button" + list[i]);
            foreach (KeyValuePair<string, ushort> axis in AxisUsage)
            {
                uint v;
                if (HidP_GetUsageValue(0, 1, 0, axis.Value, out v, d.preparsed, report, d.length) == Success)
                    state.Axes[axis.Key] = Math.Min(1, v / 32767.0);
            }
            uint hat;
            if (HidP_GetUsageValue(0, 1, 0, 0x39, out hat, d.preparsed, report, d.length) == Success && hat < 36000) state.PressHat(1, hat / 100.0);
            return state;
        }
    }

    public class StickState
    {
        /// Inputs that are down: "button7", "hat1_up".
        public readonly HashSet<string> Pressed = new HashSet<string>();
        /// Axes from 0 to 1, 0.5 being the middle.
        public readonly Dictionary<string, double> Axes = new Dictionary<string, double>();

        static readonly string[] Directions = { "up", "right", "down", "left" };

        public void PressHat(int number, double degrees)
        {
            for (int i = 0; i < 4; i++)
            {
                double away = Math.Abs(degrees - 90 * i);
                if (Math.Min(away, 360 - away) < 46) Pressed.Add("hat" + number + "_" + Directions[i]);   // a diagonal lights both
            }
        }

        /// -1 to 1. A small wobble around the middle counts as centred.
        public double Centred(string axis)
        {
            double v;
            if (axis == null || !Axes.TryGetValue(axis, out v)) return 0;
            double a = v * 2 - 1;
            return Math.Abs(a) < 0.04 ? 0 : Math.Max(-1, Math.Min(1, a));
        }
    }
}
