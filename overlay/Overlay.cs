// The Bind Studio overlay: a see-through window on top of the game that names
// every control and lights up what you press. An ordinary Windows window; it
// does not touch the game's files, memory or input.
//
//     BindStudioOverlay.exe <folder> [process id of Bind Studio]
//
// <folder> holds layout.json and settings.json (written by Bind Studio) and
// window.json (written here). See bindstudio/overlay.py.
//
// Kept to C# 5, because the compiler that ships with Windows builds it.
using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using Forms = System.Windows.Forms;
using Json = System.Collections.Generic.Dictionary<string, object>;

[assembly: AssemblyTitle("Bind Studio overlay")]
[assembly: AssemblyProduct("Bind Studio")]
[assembly: AssemblyVersion("1.0.0.0")]

namespace BindStudio
{
    static class Data
    {
        public static Json Read(string path)
        {
            for (int i = 0; i < 3; i++)
            {
                try
                {
                    using (var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
                    using (var reader = new StreamReader(stream))
                        return new JavaScriptSerializer().Deserialize<Json>(reader.ReadToEnd()) ?? new Json();
                }
                catch (FileNotFoundException) { break; }
                catch (DirectoryNotFoundException) { break; }
                catch (Exception) { Thread.Sleep(30); }   // being replaced this very moment
            }
            return new Json();
        }

        public static object Get(Json j, string key) { object v; return j != null && j.TryGetValue(key, out v) ? v : null; }
        public static string Text(Json j, string key) { return Get(j, key) as string ?? ""; }
        public static bool Flag(Json j, string key, bool other) { object v = Get(j, key); return v is bool ? (bool)v : other; }
        public static Json Child(Json j, string key) { return Get(j, key) as Json ?? new Json(); }
        public static IEnumerable List(Json j, string key) { return Get(j, key) as IEnumerable ?? new object[0]; }

        public static double Number(Json j, string key, double other)
        {
            object v = Get(j, key);
            return v is int || v is double || v is decimal || v is long ? Convert.ToDouble(v, CultureInfo.InvariantCulture) : other;
        }
    }

    /// How everything is drawn.
    class Look
    {
        public double Opacity = 0.85, Scale = 1;
        public bool Live = true;
        public Brush Text, Lit, LitText;
        public static readonly Brush Dark = Fixed("#120a14"), Chip = Fixed("#17101a"), Arrow = Fixed("#ffe45c"), Minor = Fixed("#ffc9a8"),
            Track = Fixed("#c0120a14"), OnLit = Fixed("#1a0712"), White = Fixed("#ffffff");
        public static readonly Brush EdgeLeft = Fixed("#ff8cc4"), EdgeRight = Fixed("#ffa57e");
        public static readonly Dictionary<string, Brush> Tones = new Dictionary<string, Brush> {
            { "a", Fixed("#8be58b") }, { "b", Fixed("#ff7b7b") }, { "x", Fixed("#6fcbff") }, { "y", Fixed("#ffe06b") } };
        public static readonly Typeface Bold = Face(FontWeights.Bold, FontStyles.Normal), Semi = Face(FontWeights.SemiBold, FontStyles.Normal), Slanted = Face(FontWeights.SemiBold, FontStyles.Oblique);

        static Typeface Face(FontWeight weight, FontStyle style)
        {
            string fonts = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "fonts") + Path.DirectorySeparatorChar;
            var family = Directory.Exists(fonts) ? new FontFamily(new Uri(fonts), "./#Saira, Segoe UI") : new FontFamily("Segoe UI");
            return new Typeface(family, style, weight, FontStretches.SemiCondensed);   // Windows files the font under "Saira", semi-condensed
        }

        public static Brush Fixed(string colour)
        {
            var b = new SolidColorBrush((Color)ColorConverter.ConvertFromString(colour));
            b.Freeze();
            return b;
        }

        static Brush Pick(Json s, string key, string other)
        {
            try { return Fixed(Data.Text(s, key)); } catch (Exception) { return Fixed(other); }
        }

        public Look(Json s)
        {
            Opacity = Data.Number(s, "opacity", 0.85);
            Scale = Data.Number(s, "scale", 1);
            Live = Data.Flag(s, "live", true);
            Text = Pick(s, "text", "#ffffff");
            Lit = Pick(s, "lit", "#ff5fa8");
            LitText = Pick(s, "lit_text", "#ffe45c");
        }
    }

    /// One control: its chip, its name, and a bar when it is an axis.
    class Cell : FrameworkElement
    {
        public const double Row = 23, BarSpace = 6, Gap = 6;
        readonly Look look;
        readonly string chip, arrow, text, minor, key, axis;
        readonly bool right, lever, round;
        readonly Brush tone;
        readonly string[] pair;
        readonly double chipWidth;
        public readonly double Natural;
        public double Squeeze = 1;
        public readonly bool HasBar;
        bool on, present;
        double value, across, along;

        public Cell(Json j, Look l)
        {
            look = l;
            chip = Data.Text(j, "chip"); arrow = Data.Text(j, "arrow"); text = Data.Text(j, "text"); minor = Data.Text(j, "minor");
            key = Data.Text(j, "key"); axis = Data.Text(j, "axis");
            right = Data.Text(j, "at") == "r"; lever = Data.Flag(j, "lever", false); round = Data.Flag(j, "round", false);
            Look.Tones.TryGetValue(Data.Text(j, "tone"), out tone);
            var names = new List<string>();
            foreach (object o in Data.List(j, "pair")) names.Add(o as string);
            pair = names.Count == 2 ? names.ToArray() : null;
            HasBar = axis != "";
            chipWidth = Math.Max(21, Words(chip, Look.Bold, 14, null).Width + 12 + (arrow != "" ? 18 : 0));
            double names2 = text == "" ? 0 : Words(text, Look.Semi, 18, null).Width;
            if (minor != "") names2 += Words(minor, Look.Slanted, 18, null).Width + (text == "" ? 0 : 6);
            Natural = chipWidth + Gap + names2 + 2;
            Height = Row + (HasBar ? BarSpace : 0);
        }

        static FormattedText Words(string s, Typeface face, double size, Brush brush)
        {
#pragma warning disable 618
            return new FormattedText(s, CultureInfo.InvariantCulture, FlowDirection.LeftToRight, face, size, brush ?? Look.White);
#pragma warning restore 618
        }

        static readonly Pen Outline = MakeOutline();
        static Pen MakeOutline() { var p = new Pen(Look.Dark, 4) { LineJoin = PenLineJoin.Round }; p.Freeze(); return p; }

        static double Outlined(DrawingContext dc, string s, Typeface face, Brush brush, double x)
        {
            FormattedText words = Words(s, face, 18, brush);
            Geometry shape = words.BuildGeometry(new Point(x, (Row - words.Height) / 2));
            dc.DrawGeometry(null, Outline, shape);
            dc.DrawGeometry(brush, null, shape);
            return words.Width;
        }

        // solid arrows; the thin ones in fonts are unreadable over a game
        static readonly Geometry One = Geometry.Parse("M8,.8 L15.2,8.6 11,8.6 11,15.2 5,15.2 5,8.6 .8,8.6Z"), Two = Geometry.Parse("M8,0 L14.4,6 10.6,6 10.6,10 14.4,10 8,16 1.6,10 5.4,10 5.4,6 1.6,6Z");

        protected override void OnRender(DrawingContext dc)
        {
            double start = right ? ActualWidth / Squeeze - chipWidth - 1 : 1;
            dc.PushTransform(new ScaleTransform(Squeeze, Squeeze, right ? 0 : 0, Row / 2));
            dc.PushOpacity(on ? 1 : look.Opacity);
            double textWidth = Natural - chipWidth - Gap - 2, x = right ? start - Gap - textWidth : start + chipWidth + Gap;
            if (text != "") x += Outlined(dc, text, Look.Semi, on ? look.LitText : look.Text, x) + 6;
            if (minor != "") Outlined(dc, minor, Look.Slanted, on ? look.LitText : Look.Minor, x);
            var box = new Rect(start, 1.5, chipWidth, 20);
            double corner = round ? 10 : 5;
            dc.DrawRoundedRectangle(on ? look.Lit : Look.Chip, new Pen(on ? Look.White : right ? Look.EdgeRight : Look.EdgeLeft, 1.5), box, corner, corner);
            FormattedText name = Words(chip, Look.Bold, 14, on ? Look.OnLit : tone ?? Look.White);
            double inner = name.Width + (arrow != "" ? 18 : 0), cx = start + (chipWidth - inner) / 2;
            dc.DrawText(name, new Point(cx, 11.5 - name.Height / 2));
            if (arrow != "")
            {
                bool two = arrow == "lr" || arrow == "ud";
                double turn = arrow == "right" || arrow == "lr" ? 90 : arrow == "down" ? 180 : arrow == "left" ? 270 : 0;
                dc.PushTransform(new TranslateTransform(cx + name.Width + 4, 4.5));
                dc.PushTransform(new ScaleTransform(14 / 16.0, 14 / 16.0));
                dc.PushTransform(new RotateTransform(turn, 8, 8));
                dc.DrawGeometry(on ? Look.OnLit : Look.Arrow, null, two ? Two : One);
                dc.Pop(); dc.Pop(); dc.Pop();
            }
            dc.Pop();
            if (present && pair != null && (across != 0 || along != 0))
                dc.DrawEllipse(Look.Arrow, new Pen(Look.Dark, 1.5), new Point(start + chipWidth / 2 + across * (chipWidth / 2 - 5), 11.5 + along * 7), 4.5, 4.5);
            dc.Pop();
            if (present && HasBar) DrawBar(dc);
        }

        void DrawBar(DrawingContext dc)
        {
            double width = Math.Min(ActualWidth, Natural * Squeeze) - 4, left = right ? ActualWidth - width - 2 : 2, top = Row + 0.5;
            dc.DrawRoundedRectangle(Look.Track, null, new Rect(left, top, width, 5), 2, 2);
            double from, to;
            if (lever) { from = left + 1; to = from + value * (width - 2); }
            else
            {
                double middle = left + width / 2, reach = value * (width / 2 - 1);
                from = Math.Min(middle, middle + reach); to = Math.Max(middle, middle + reach);
                if (to - from < 3) { from = middle - 1.5; to = middle + 1.5; }
            }
            if (to > from) dc.DrawRectangle(look.Lit, null, new Rect(from, top + 1, to - from, 3));
        }

        /// Redraws only when something about this control changed.
        public void Update(StickState s)
        {
            bool nowPresent = s != null && look.Live, nowOn = false;
            double v = 0, a = 0, b = 0;
            if (nowPresent)
            {
                if (pair != null) { a = s.Centred(pair[0]); b = s.Centred(pair[1]); nowOn = a != 0 || b != 0; }
                else if (HasBar)
                {
                    double raw;
                    if (!s.Axes.TryGetValue(axis, out raw)) nowPresent = false;
                    else if (lever) v = raw;
                    else v = axis == "y" ? -s.Centred(axis) : s.Centred(axis);   // stick pushed forward fills to the right
                }
                else nowOn = s.Pressed.Contains(key);
            }
            if (nowPresent == present && nowOn == on && Math.Abs(v - value) < 0.006 && Math.Abs(a - across) < 0.02 && Math.Abs(b - along) < 0.02) return;
            present = nowPresent; on = nowOn; value = v; across = a; along = b;
            InvalidateVisual();
        }
    }

    /// One controller's controls, laid out in lines.
    class Panel : Canvas
    {
        const double Wide = 460, Edge = 6, Between = 14;
        readonly List<Cell> cells = new List<Cell>();
        readonly int vjoy;

        public Panel(Json j, Look look)
        {
            vjoy = (int)Data.Number(j, "vjoy", 0);
            Width = Wide;
            double y = 4;
            foreach (object lineObject in Data.List(j, "lines"))
            {
                var line = new List<Cell>();
                var at = new List<string>();
                foreach (object c in (IEnumerable)lineObject)
                {
                    var data = (Json)c;
                    line.Add(new Cell(data, look));
                    at.Add(Data.Text(data, "at"));
                }
                double room = Wide - 2 * Edge - Between * (line.Count - 1), needed = 0, height = 0;
                foreach (Cell c in line) { needed += c.Natural; height = Math.Max(height, c.Height); }
                double squeeze = Math.Min(1, room / needed), x = Edge;
                for (int i = 0; i < line.Count; i++)
                {
                    Cell c = line[i];
                    c.Squeeze = squeeze;
                    c.Width = c.Natural * squeeze;
                    double left = at[i] == "r" ? Wide - Edge - c.Width : at[i] == "c" ? (Wide - c.Width) / 2 : Edge;
                    if (at[i] == "c" && line.Count == 3)   // the middle one goes halfway between its neighbours
                    {
                        double from = x, to = Wide - Edge - line[2].Natural * squeeze;
                        left = from + (to - from - c.Width) / 2;
                    }
                    SetLeft(c, left); SetTop(c, y);
                    x = left + c.Width;
                    Children.Add(c); cells.Add(c);
                }
                y += height;
            }
            Height = y + 4;
        }

        public void Update(VirtualSticks sticks) { Show(sticks.State(vjoy)); }
        public void Show(StickState s) { foreach (Cell c in cells) c.Update(s); }
        public int VJoy { get { return vjoy; } }
    }

    class OverlayWindow : Window
    {
        [DllImport("user32.dll")] static extern int GetWindowLong(IntPtr h, int i);
        [DllImport("user32.dll")] static extern int SetWindowLong(IntPtr h, int i, int v);
        [DllImport("user32.dll")] static extern bool RegisterHotKey(IntPtr h, int id, uint modifiers, uint key);
        [DllImport("user32.dll")] static extern bool UnregisterHotKey(IntPtr h, int id);
        [DllImport("user32.dll")] static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int w, int height, uint flags);

        const int ExtendedStyle = -20, ClickThrough = 0x20, NoFocus = 0x08000000, ToolWindow = 0x80;
        const uint ScrollLock = 0x91, Shift = 4, NoRepeat = 0x4000;

        readonly string folder;
        readonly bool testing;
        readonly StackPanel panels = new StackPanel();
        readonly Border frame = new Border { BorderThickness = new Thickness(2), CornerRadius = new CornerRadius(10), Padding = new Thickness(4) };
        readonly Border bar = new Border { Background = Look.Fixed("#f0211423"), CornerRadius = new CornerRadius(8), Padding = new Thickness(8), Margin = new Thickness(0, 6, 0, 0) };
        VirtualSticks sticks = new VirtualSticks();
        Look look;
        IntPtr handle;
        Forms.NotifyIcon tray;
        DateTime layoutTime, settingsTime, retry;
        double lastCommand = -1;
        bool locked, hotkeys, hotkeysTaken;

        public OverlayWindow(string folder, bool testing)
        {
            this.folder = folder;
            this.testing = testing;
            Title = "Bind Studio overlay";
            WindowStyle = WindowStyle.None; AllowsTransparency = true; Background = Brushes.Transparent; Topmost = true;
            ShowInTaskbar = false; ShowActivated = false; ResizeMode = ResizeMode.NoResize; SizeToContent = SizeToContent.WidthAndHeight;
            var all = new StackPanel();
            all.Children.Add(panels);
            all.Children.Add(bar);
            var grab = new Grid();
            grab.Children.Add(new Border { Background = Look.Fixed("#02000000"), Margin = new Thickness(-4) });   // lets you grab the empty parts
            grab.Children.Add(all);
            frame.Child = grab;
            Content = frame;
            bar.Child = BuildBar();

            Json w = Data.Read(Path.Combine(folder, "window.json"));
            Left = Data.Number(w, "x", 60); Top = Data.Number(w, "y", 60);
            locked = Data.Flag(w, "locked", false);
            ReadSettings(true);
            ReadLayout();
            MouseLeftButtonDown += delegate { if (!locked) { try { DragMove(); } catch (InvalidOperationException) { } Save(); } };
            SourceInitialized += delegate { Prepare(); };
            Closed += delegate { Finish(); };
        }

        UIElement BuildBar()
        {
            var row = new StackPanel { Orientation = Orientation.Horizontal };
            row.Children.Add(new TextBlock { Text = "Drag me where you want me", Foreground = Look.Fixed("#fbf1f4"), FontSize = 14, VerticalAlignment = VerticalAlignment.Center, Margin = new Thickness(4, 0, 14, 0) });
            row.Children.Add(MakeButton("Lock in place", "#ff6fae", "#2a0f1f", delegate { SetLocked(true); }));
            row.Children.Add(MakeButton("Hide", "#3a2740", "#fbf1f4", delegate { ShowOrHide(); }));
            return row;
        }

        static UIElement MakeButton(string text, string back, string fore, Action click)
        {
            var b = new Border { Background = Look.Fixed(back), CornerRadius = new CornerRadius(6), Padding = new Thickness(12, 5, 12, 6), Margin = new Thickness(0, 0, 6, 0), Cursor = Cursors.Hand,
                Child = new TextBlock { Text = text, Foreground = Look.Fixed(fore), FontSize = 14, FontWeight = FontWeights.SemiBold } };
            b.MouseLeftButtonDown += delegate(object o, MouseButtonEventArgs e) { e.Handled = true; };
            b.MouseLeftButtonUp += delegate { click(); };
            return b;
        }

        // -------------------------------------------------------------- the two files from Bind Studio

        static DateTime Stamp(string path) { return File.Exists(path) ? File.GetLastWriteTimeUtc(path) : DateTime.MinValue; }

        void ReadSettings(bool first)
        {
            string path = Path.Combine(folder, "settings.json");
            settingsTime = Stamp(path);
            Json s = Data.Read(path);
            if (s.Count == 0 && !first) return;
            look = new Look(s);
            frame.LayoutTransform = new ScaleTransform(look.Scale, look.Scale);
            panels.Orientation = Data.Text(s, "arrange") == "stacked" ? Orientation.Vertical : Orientation.Horizontal;
            bool want = Data.Flag(s, "hotkeys", true);
            if (want != hotkeys) { hotkeys = want; SetHotkeys(); }
            Json command = Data.Child(s, "cmd");
            double id = Data.Number(command, "id", 0);
            bool fresh = !first && id != lastCommand;
            lastCommand = id;
            if (fresh) Obey(Data.Text(command, "do"), Data.Text(command, "value"));
        }

        void ReadLayout()
        {
            string path = Path.Combine(folder, "layout.json");
            layoutTime = Stamp(path);
            Json layout = Data.Read(path);
            panels.Children.Clear();
            foreach (object p in Data.List(layout, "panels"))
            {
                var panel = new Panel((Json)p, look) { Margin = new Thickness(4, 0, 4, 0), VerticalAlignment = VerticalAlignment.Top };
                if (panel.Height > 10) panels.Children.Add(panel);
            }
            if (panels.Children.Count == 0)
                panels.Children.Add(new TextBlock { Text = "Nothing to show yet. Name some controls in Bind Studio.", Foreground = look.Text, FontSize = 16, Margin = new Thickness(12) });
        }

        void Obey(string what, string value)
        {
            if (what == "quit") { Close(); return; }
            if (what == "lock" || what == "unlock") { if (!IsVisible) Show(); SetLocked(what == "lock"); }
            if (what == "spot") { if (!IsVisible) Show(); UpdateLayout(); MoveTo(value); }
        }

        void MoveTo(string spot)
        {
            var screen = Forms.Screen.FromHandle(handle).Bounds;
            Matrix toUnits = PresentationSource.FromVisual(this).CompositionTarget.TransformFromDevice;
            Point a = toUnits.Transform(new Point(screen.Left, screen.Top)), b = toUnits.Transform(new Point(screen.Right, screen.Bottom));
            const double margin = 12;
            Left = spot.EndsWith("left") ? a.X + margin : spot.EndsWith("right") ? b.X - ActualWidth - margin : (a.X + b.X - ActualWidth) / 2;
            Top = spot.StartsWith("top") ? a.Y + margin : b.Y - ActualHeight - margin;
            Save();
        }

        void Save()
        {
            if (testing) return;
            var data = new Json { { "x", Left }, { "y", Top }, { "locked", locked }, { "visible", IsVisible }, { "hotkeys", hotkeys && !hotkeysTaken } };
            try { File.WriteAllText(Path.Combine(folder, "window.json"), new JavaScriptSerializer().Serialize(data)); } catch (IOException) { } catch (UnauthorizedAccessException) { }
        }

        // -------------------------------------------------------------- the window itself

        void Prepare()
        {
            handle = new WindowInteropHelper(this).Handle;
            HwndSource.FromHwnd(handle).AddHook(delegate(IntPtr h, int message, IntPtr w, IntPtr l, ref bool handled)
            {
                if (message == 0x0312)
                {
                    if (w.ToInt32() == 1) ShowOrHide();
                    if (w.ToInt32() == 2) { if (!IsVisible) Show(); SetLocked(!locked); }
                    handled = true;
                }
                return IntPtr.Zero;
            });
            SetHotkeys();
            SetLocked(locked);
            if (!OnSomeScreen()) { Left = 60; Top = 60; }
        }

        bool OnSomeScreen()
        {
            return Left + 100 < SystemParameters.VirtualScreenLeft + SystemParameters.VirtualScreenWidth && Left > SystemParameters.VirtualScreenLeft - 200
                && Top + 60 < SystemParameters.VirtualScreenTop + SystemParameters.VirtualScreenHeight && Top > SystemParameters.VirtualScreenTop - 60 || testing;
        }

        void SetHotkeys()
        {
            if (handle == IntPtr.Zero) return;
            UnregisterHotKey(handle, 1); UnregisterHotKey(handle, 2);
            hotkeysTaken = hotkeys && !(RegisterHotKey(handle, 1, NoRepeat, ScrollLock) & RegisterHotKey(handle, 2, NoRepeat | Shift, ScrollLock));
        }

        public void SetLocked(bool on)
        {
            locked = on;
            bar.Visibility = on ? Visibility.Collapsed : Visibility.Visible;
            frame.BorderBrush = on ? Brushes.Transparent : Look.Fixed("#ff6fae");
            int style = GetWindowLong(handle, ExtendedStyle) | NoFocus | ToolWindow;
            SetWindowLong(handle, ExtendedStyle, on ? style | ClickThrough : style & ~ClickThrough);   // locked: clicks go straight to the game
            Save();
        }

        void ShowOrHide() { if (IsVisible) Hide(); else Show(); Save(); }

        public void Run(int parent)
        {
            Process owner = null;
            if (parent != 0) try { owner = Process.GetProcessById(parent); } catch (ArgumentException) { return; }
            tray = new Forms.NotifyIcon { Text = "Bind Studio overlay", Icon = System.Drawing.Icon.ExtractAssociatedIcon(Assembly.GetExecutingAssembly().Location) };
            var menu = new Forms.ContextMenuStrip();
            menu.Items.Add("Show or hide", null, delegate { ShowOrHide(); });
            menu.Items.Add("Move it or lock it", null, delegate { if (!IsVisible) Show(); SetLocked(!locked); });
            menu.Items.Add("Turn off", null, delegate { Close(); });
            tray.ContextMenuStrip = menu;
            tray.DoubleClick += delegate { ShowOrHide(); };
            tray.Visible = true;

            sticks.Open();
            var input = new DispatcherTimer(DispatcherPriority.Background) { Interval = TimeSpan.FromMilliseconds(33) };
            input.Tick += delegate { if (IsVisible && look.Live) RefreshInput(); };
            input.Start();
            var files = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(200) };
            files.Tick += delegate
            {
                if (Stamp(Path.Combine(folder, "settings.json")) != settingsTime) { ReadSettings(false); ReadLayout(); }
                else if (Stamp(Path.Combine(folder, "layout.json")) != layoutTime) ReadLayout();
            };
            files.Start();
            var second = new DispatcherTimer { Interval = TimeSpan.FromSeconds(1) };
            second.Tick += delegate
            {
                if (owner != null && owner.HasExited) { Close(); return; }
                if (IsVisible) SetWindowPos(handle, new IntPtr(-1), 0, 0, 0, 0, 0x13);   // some games push themselves back on top
            };
            second.Start();
            Show();
            Save();
            Dispatcher.Run();
        }

        void RefreshInput()
        {
            if (DateTime.Now > retry && sticks.Lost) { sticks.Close(); sticks = new VirtualSticks(); sticks.Open(); retry = DateTime.Now.AddSeconds(3); }
            foreach (UIElement p in panels.Children) if (p is Panel) ((Panel)p).Update(sticks);
        }

        void Finish()
        {
            Save();
            sticks.Close();
            if (tray != null) { tray.Visible = false; tray.Dispose(); }
            UnregisterHotKey(handle, 1); UnregisterHotKey(handle, 2);
            Dispatcher.CurrentDispatcher.BeginInvokeShutdown(DispatcherPriority.Background);
        }

        // -------------------------------------------------------------- self-check: --test <folder> <picture prefix>

        public void Test(string prefix)
        {
            Left = -9000; Top = -9000;
            Show();
            var report = new Json();
            foreach (string step in new[] { "open", "locked" })
            {
                SetLocked(step == "locked");
                foreach (UIElement p in panels.Children)
                {
                    if (!(p is Panel)) continue;
                    var s = new StickState();
                    if (step == "locked")
                    {
                        foreach (string a in new[] { "x", "y", "z", "rotx", "roty", "rotz", "slider1", "slider2" }) s.Axes[a] = 0.5;
                        s.Axes["x"] = 0.9; s.Axes["y"] = 0.2; s.Axes["rotx"] = 0.9; s.Axes["rotz"] = 0.8; s.Axes["slider2"] = 0.4;
                        foreach (int b in new[] { 1, 3, 7, 9, 14, 18 }) s.Pressed.Add("button" + b);
                        s.PressHat(1, ((Panel)p).VJoy == 1 ? 45 : 90);
                    }
                    ((Panel)p).Show(step == "locked" ? s : null);
                }
                UpdateLayout();
                Dispatcher.Invoke(DispatcherPriority.ApplicationIdle, new Action(delegate { }));
                var picture = new RenderTargetBitmap((int)Math.Ceiling(ActualWidth * 2), (int)Math.Ceiling(ActualHeight * 2), 192, 192, PixelFormats.Pbgra32);
                picture.Render((Visual)Content);
                var png = new PngBitmapEncoder();
                png.Frames.Add(BitmapFrame.Create(picture));
                using (var file = File.Create(prefix + "-" + step + ".png")) png.Save(file);
                int style = GetWindowLong(handle, ExtendedStyle);
                report[step] = new Json { { "topmost", (style & 8) != 0 }, { "clickThrough", (style & ClickThrough) != 0 }, { "noFocus", (style & NoFocus) != 0 }, { "width", ActualWidth }, { "height", ActualHeight } };
            }
            report["hotkeys"] = !hotkeysTaken;
            ShowOrHide(); report["hides"] = !IsVisible;
            ShowOrHide(); report["showsAgain"] = IsVisible;
            report["virtualControllers"] = sticks.Open();
            Thread.Sleep(300);
            report["readsInput"] = sticks.State(1) != null;
            File.WriteAllText(prefix + ".json", new JavaScriptSerializer().Serialize(report));
            Close();
        }
    }

    static class Program
    {
        [STAThread]
        static int Main(string[] args)
        {
            if (args.Length == 3 && args[0] == "--test") { new OverlayWindow(args[1], true).Test(args[2]); return 0; }
            if (args.Length == 0 || !Directory.Exists(args[0]))
            {
                MessageBox.Show("This is the overlay part of Bind Studio. Open Bind Studio and turn the overlay on there.", "Bind Studio overlay");
                return 1;
            }
            using (var only = new Mutex(false, "BindStudioOverlay"))
            {
                try { if (!only.WaitOne(3000)) return 0; } catch (AbandonedMutexException) { }
                int parent = 0;
                if (args.Length > 1) int.TryParse(args[1], out parent);
                new OverlayWindow(args[0], false).Run(parent);
                only.ReleaseMutex();
            }
            return 0;
        }
    }
}
