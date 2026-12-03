// Modern warm-toned, frameless startup splash for the personal desktop EXE.
using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Windows.Forms;

namespace XunqiLauncher
{
    internal sealed class StartupWindow : Form
    {
        private readonly Label status;
        private readonly Timer fade;
        private readonly Timer pulse;
        private int phase;

        internal StartupWindow(Icon icon, Action cancel)
        {
            Text = "寻栖";
            Icon = icon;
            FormBorderStyle = FormBorderStyle.None;
            StartPosition = FormStartPosition.CenterScreen;
            ClientSize = new Size(460, 208);
            MinimumSize = MaximumSize = Size;
            MaximizeBox = false;
            MinimizeBox = false;
            ShowInTaskbar = true;
            BackColor = Color.FromArgb(255, 249, 240);
            DoubleBuffered = true;
            Opacity = 0;
            Font = new Font("Microsoft YaHei UI", 9.5f, FontStyle.Regular);

            status = new Label();
            status.Text = "正在准备本地服务…";
            status.AutoSize = false;
            status.Location = new Point(34, 138);
            status.Size = new Size(322, 22);
            status.BackColor = Color.Transparent;
            status.ForeColor = Color.FromArgb(120, 92, 68);
            status.Font = new Font("Microsoft YaHei UI", 9f, FontStyle.Regular);
            Controls.Add(status);

            Button cancelButton = new Button();
            cancelButton.Text = "取消";
            cancelButton.FlatStyle = FlatStyle.Flat;
            cancelButton.FlatAppearance.BorderSize = 0;
            cancelButton.BackColor = Color.FromArgb(247, 236, 223);
            cancelButton.ForeColor = Color.FromArgb(120, 84, 58);
            cancelButton.Font = new Font("Microsoft YaHei UI", 8.5f, FontStyle.Regular);
            cancelButton.Location = new Point(368, 146);
            cancelButton.Size = new Size(64, 30);
            cancelButton.Cursor = Cursors.Hand;
            cancelButton.Click += delegate { cancel(); };
            Controls.Add(cancelButton);

            pulse = new Timer();
            pulse.Interval = 28;
            pulse.Tick += delegate { phase = (phase + 8) % 360; Invalidate(); };
            pulse.Start();

            fade = new Timer();
            fade.Interval = 24;
            fade.Tick += delegate
            {
                if (Opacity >= 1) { fade.Stop(); return; }
                Opacity += 0.14;
            };
            fade.Start();

            KeyPreview = true;
            KeyDown += delegate(object s, KeyEventArgs e)
            {
                if (e.KeyCode == Keys.Escape) cancel();
            };
        }

        protected override void OnResize(EventArgs e)
        {
            base.OnResize(e);
            using (GraphicsPath path = Round(new Rectangle(0, 0, Width, Height), 20))
                Region = new Region(path);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            Rectangle full = new Rectangle(0, 0, Width - 1, Height - 1);
            using (GraphicsPath path = Round(full, 20))
            using (LinearGradientBrush bg = new LinearGradientBrush(
                new Rectangle(0, 0, Math.Max(1, Width), Math.Max(1, Height)),
                Color.FromArgb(255, 252, 246), Color.FromArgb(250, 238, 224), 25f))
                g.FillPath(bg, path);

            Rectangle mark = new Rectangle(34, 40, 62, 62);
            using (GraphicsPath mp = Round(mark, 18))
            using (LinearGradientBrush mb = new LinearGradientBrush(
                mark, Color.FromArgb(196, 138, 94), Color.FromArgb(171, 119, 84), 45f))
                g.FillPath(mb, mp);
            using (Font f = new Font("Microsoft YaHei UI", 25, FontStyle.Bold))
            using (StringFormat sf = new StringFormat())
            {
                sf.Alignment = StringAlignment.Center;
                sf.LineAlignment = StringAlignment.Center;
                g.DrawString("栖", f, Brushes.White, mark, sf);
            }

            using (Font tf = new Font("Microsoft YaHei UI", 20, FontStyle.Bold))
                g.DrawString("寻栖", tf, new SolidBrush(Color.FromArgb(92, 60, 40)), 116f, 38f);
            using (Font subf = new Font("Microsoft YaHei UI", 9f, FontStyle.Regular))
                g.DrawString("让每一次入住，都更从容", subf,
                    new SolidBrush(Color.FromArgb(150, 118, 92)), 118f, 80f);

            Rectangle track = new Rectangle(34, 176, 300, 6);
            using (GraphicsPath tp = Round(track, 3))
            using (SolidBrush tb = new SolidBrush(Color.FromArgb(238, 224, 210)))
                g.FillPath(tb, tp);
            double t = (Math.Sin(phase * Math.PI / 180.0) + 1) / 2.0;
            int barW = 96;
            int barX = track.X + (int)((track.Width - barW) * t);
            Rectangle bar = new Rectangle(barX, track.Y, barW, track.Height);
            using (GraphicsPath bp = Round(bar, 3))
            using (LinearGradientBrush bb = new LinearGradientBrush(
                new Rectangle(barX - 1, 0, barW + 2, 2),
                Color.FromArgb(196, 138, 94), Color.FromArgb(171, 119, 84), 0f))
                g.FillPath(bb, bp);
        }

        private static GraphicsPath Round(Rectangle r, int radius)
        {
            GraphicsPath path = new GraphicsPath();
            int d = radius * 2;
            if (d > r.Width) d = r.Width;
            if (d > r.Height) d = r.Height;
            if (d <= 0) { path.AddRectangle(r); return path; }
            path.AddArc(r.X, r.Y, d, d, 180, 90);
            path.AddArc(r.Right - d, r.Y, d, d, 270, 90);
            path.AddArc(r.Right - d, r.Bottom - d, d, d, 0, 90);
            path.AddArc(r.X, r.Bottom - d, d, d, 90, 90);
            path.CloseFigure();
            return path;
        }

        internal void SetStatus(string message)
        {
            status.Text = message;
            status.Refresh();
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing)
            {
                if (pulse != null) pulse.Dispose();
                if (fade != null) fade.Dispose();
            }
            base.Dispose(disposing);
        }
    }
}
