using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;

// Reproducible vector artwork. Small taskbar sizes are rasterised separately.
internal static class IconFactory
{
    static byte[] ImageAt(int size)
    {
        using (var bitmap = new Bitmap(size * 4, size * 4, PixelFormat.Format32bppArgb))
        using (var g = Graphics.FromImage(bitmap))
        using (var tile = new GraphicsPath())
        using (var gradient = new LinearGradientBrush(new Point(6, 3), new Point(58, 64),
                                                     Color.FromArgb(118, 198, 255), Color.FromArgb(115, 115, 255)))
        using (var ink = new SolidBrush(Color.FromArgb(15, 25, 43)))
        {
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.ScaleTransform(size / 16f, size / 16f);
            tile.AddArc(2, 2, 26, 26, 180, 90);
            tile.AddArc(36, 2, 26, 26, 270, 90);
            tile.AddArc(36, 36, 26, 26, 0, 90);
            tile.AddArc(2, 36, 26, 26, 90, 90);
            tile.CloseFigure();
            g.FillPath(gradient, tile);
            g.FillPolygon(ink, new[] { new Point(13, 15), new Point(38, 15), new Point(28, 23), new Point(13, 23) });
            g.FillPolygon(ink, new[] { new Point(13, 41), new Point(28, 41), new Point(38, 49), new Point(13, 49) });
            g.FillRectangle(ink, 13, 28, 12, 8);
            g.FillPolygon(ink, new[] { new Point(30, 19), new Point(53, 32), new Point(30, 45) });
            using (var scaled = new Bitmap(size, size, PixelFormat.Format32bppArgb))
            using (var output = Graphics.FromImage(scaled))
            using (var buffer = new MemoryStream())
            {
                output.InterpolationMode = InterpolationMode.HighQualityBicubic;
                output.PixelOffsetMode = PixelOffsetMode.HighQuality;
                output.DrawImage(bitmap, new Rectangle(0, 0, size, size));
                scaled.Save(buffer, ImageFormat.Png);
                return buffer.ToArray();
            }
        }
    }

    static void Main(string[] args)
    {
        var sizes = new[] {16, 20, 24, 32, 40, 48, 64, 96, 128, 256};
        var images = new List<byte[]>();
        using (var writer = new BinaryWriter(File.Create(args[0])))
        {
            writer.Write((short)0); writer.Write((short)1); writer.Write((short)sizes.Length);
            int offset = 6 + sizes.Length * 16;
            foreach (int size in sizes)
            {
                byte[] bytes = ImageAt(size);
                images.Add(bytes);
                writer.Write((byte)size); writer.Write((byte)size);
                writer.Write((short)0); writer.Write((short)1); writer.Write((short)32);
                writer.Write(bytes.Length); writer.Write(offset);
                offset += bytes.Length;
            }
            foreach (var bytes in images) writer.Write(bytes);
        }
    }
}
