using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("Nioh: Complete Edition — Українізатор")]
[assembly: AssemblyDescription("Офіційно-якісна українська локалізація Nioh: Complete Edition (базова гра + 3 DLC + шрифти + текстури)")]
[assembly: AssemblyProduct("Nioh: Complete Edition — Українізатор")]
[assembly: AssemblyVersion("1.0.0.0")]
[assembly: AssemblyFileVersion("1.0.0.0")]

namespace NiohUkInstaller
{
    // =========================================================================
    // Embedded Patch Payload Structures
    // =========================================================================

    internal sealed class FontGlyphPatch
    {
        public ushort Codepoint;
        public byte[] Desc8;   // 8 bytes: w, h, u2, u3, adv, s1, s2, s3
        public byte[] Bitmap;  // 800 bytes (4bpp 40x40)
    }

    internal sealed class FontEntryPatch
    {
        public int EntryIndex;
        public List<FontGlyphPatch> Glyphs = new List<FontGlyphPatch>();
    }

    internal sealed class TextItemPatch
    {
        public ushort Sub;
        public int Id;
        public string Text;
    }

    internal sealed class TextTablePatch
    {
        public int EntryIndex;
        public List<TextItemPatch> Items = new List<TextItemPatch>();
    }

    internal sealed class SpriteItemPatch
    {
        public string Name;
        public ushort Width;
        public ushort Height;
        public byte[] Dxt5Data;
    }

    internal sealed class SpritePackPatch
    {
        public int EntryIndex;
        public List<SpriteItemPatch> Sprites = new List<SpriteItemPatch>();
    }

    internal sealed class UkPatchPayload
    {
        public string Version;
        public int TotalStrings;
        public List<FontEntryPatch> Fonts = new List<FontEntryPatch>();
        public List<TextTablePatch> Tables = new List<TextTablePatch>();
        public List<SpritePackPatch> SpritePacks = new List<SpritePackPatch>();

        public static UkPatchPayload LoadEmbedded()
        {
            Assembly asm = Assembly.GetExecutingAssembly();
            Stream raw = asm.GetManifestResourceStream("uk_patch_payload.dat");
            if (raw == null)
            {
                string[] names = asm.GetManifestResourceNames();
                for (int i = 0; i < names.Length; i++)
                {
                    if (names[i].EndsWith("uk_patch_payload.dat", StringComparison.OrdinalIgnoreCase))
                    {
                        raw = asm.GetManifestResourceStream(names[i]);
                        break;
                    }
                }
            }
            if (raw == null)
                throw new InvalidOperationException("Внутрішній ресурс uk_patch_payload.dat не знайдено у виконуваному файлі.");

            using (raw)
            using (GZipStream gz = new GZipStream(raw, CompressionMode.Decompress))
            using (MemoryStream ms = new MemoryStream())
            {
                gz.CopyTo(ms);
                ms.Position = 0;
                using (BinaryReader br = new BinaryReader(ms, Encoding.UTF8))
                {
                    string magic = Encoding.ASCII.GetString(br.ReadBytes(8));
                    if (magic != "NIOHUK01")
                        throw new InvalidDataException("Невірний формат пакету локалізації: " + magic);

                    UkPatchPayload p = new UkPatchPayload();
                    ushort vlen = br.ReadUInt16();
                    p.Version = Encoding.UTF8.GetString(br.ReadBytes(vlen));
                    p.TotalStrings = (int)br.ReadUInt32();

                    // Section 1: Fonts
                    uint fcnt = br.ReadUInt32();
                    for (uint i = 0; i < fcnt; i++)
                    {
                        FontEntryPatch fe = new FontEntryPatch();
                        fe.EntryIndex = (int)br.ReadUInt32();
                        uint gcnt = br.ReadUInt32();
                        for (uint j = 0; j < gcnt; j++)
                        {
                            FontGlyphPatch g = new FontGlyphPatch();
                            g.Codepoint = br.ReadUInt16();
                            g.Desc8 = br.ReadBytes(8);
                            g.Bitmap = br.ReadBytes(800);
                            fe.Glyphs.Add(g);
                        }
                        p.Fonts.Add(fe);
                    }

                    // Section 2: Texts
                    uint tcnt = br.ReadUInt32();
                    for (uint i = 0; i < tcnt; i++)
                    {
                        TextTablePatch tb = new TextTablePatch();
                        tb.EntryIndex = (int)br.ReadUInt32();
                        uint icnt = br.ReadUInt32();
                        for (uint j = 0; j < icnt; j++)
                        {
                            TextItemPatch ti = new TextItemPatch();
                            ti.Sub = br.ReadUInt16();
                            ti.Id = (int)br.ReadUInt32();
                            int slen = (int)br.ReadUInt32();
                            ti.Text = Encoding.UTF8.GetString(br.ReadBytes(slen));
                            tb.Items.Add(ti);
                        }
                        p.Tables.Add(tb);
                    }

                    // Section 3: UI Sprites
                    uint pcnt = br.ReadUInt32();
                    for (uint i = 0; i < pcnt; i++)
                    {
                        SpritePackPatch sp = new SpritePackPatch();
                        sp.EntryIndex = (int)br.ReadUInt32();
                        uint scnt = br.ReadUInt32();
                        for (uint j = 0; j < scnt; j++)
                        {
                            SpriteItemPatch si = new SpriteItemPatch();
                            ushort nlen = br.ReadUInt16();
                            si.Width = br.ReadUInt16();
                            si.Height = br.ReadUInt16();
                            int dlen = (int)br.ReadUInt32();
                            si.Name = Encoding.ASCII.GetString(br.ReadBytes(nlen));
                            si.Dxt5Data = br.ReadBytes(dlen);
                            sp.Sprites.Add(si);
                        }
                        p.SpritePacks.Add(sp);
                    }

                    return p;
                }
            }
        }
    }

    // =========================================================================
    // Koei Tecmo Binary Formats: K300 (.lnk), load_inf, G1N, UTF-16LE Msg, TLSK3100
    // =========================================================================

    internal struct LnkEntry
    {
        public ulong Offset;
        public ulong ZSize;
        public ulong Size;
        public ulong Flag;
    }

    internal sealed class LnkArchive
    {
        public string FilePath;
        public uint Zero;
        public ulong FileCount;
        public ulong ArchiveSize;
        public ulong Align;
        public LnkEntry[] Entries;

        public LnkArchive(string path)
        {
            FilePath = path;
            using (FileStream fs = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read))
            using (BinaryReader br = new BinaryReader(fs))
            {
                string magic = Encoding.ASCII.GetString(br.ReadBytes(4));
                if (magic != "K300")
                    throw new InvalidDataException("Невідомий заголовок архіву (" + magic + "): " + path);
                Zero = br.ReadUInt32();
                FileCount = br.ReadUInt64();
                ArchiveSize = br.ReadUInt64();
                Align = br.ReadUInt64();

                Entries = new LnkEntry[(int)FileCount];
                for (int i = 0; i < Entries.Length; i++)
                {
                    Entries[i].Offset = br.ReadUInt64();
                    Entries[i].ZSize = br.ReadUInt64();
                    Entries[i].Size = br.ReadUInt64();
                    Entries[i].Flag = br.ReadUInt64();
                }
            }
        }

        public static ulong AlignUp(ulong value, ulong align)
        {
            return (value + align - 1UL) & ~(align - 1UL);
        }

        public byte[] ReadEntry(int index)
        {
            LnkEntry e = Entries[index];
            if (e.Flag != 0)
                throw new NotSupportedException("Стиснений запис не підтримується: #" + index);
            using (FileStream fs = new FileStream(FilePath, FileMode.Open, FileAccess.Read, FileShare.Read))
            {
                fs.Seek((long)e.Offset, SeekOrigin.Begin);
                byte[] buf = new byte[(int)e.Size];
                ReadExact(fs, buf, 0, buf.Length);
                return buf;
            }
        }

        public static void ReadExact(Stream s, byte[] buf, int offset, int count)
        {
            int pos = 0;
            while (pos < count)
            {
                int r = s.Read(buf, offset + pos, count - pos);
                if (r <= 0) throw new EndOfStreamException("Несподіваний кінець файлу під час читання.");
                pos += r;
            }
        }

        public void Repack(string outLnkPath, Dictionary<int, byte[]> replacements, string origLoadInf, string outLoadInf)
        {
            int count = Entries.Length;
            byte[][] items = new byte[count][];
            using (FileStream fs = new FileStream(FilePath, FileMode.Open, FileAccess.Read, FileShare.Read))
            {
                for (int i = 0; i < count; i++)
                {
                    byte[] repl;
                    if (replacements.TryGetValue(i, out repl))
                    {
                        items[i] = repl;
                    }
                    else
                    {
                        LnkEntry e = Entries[i];
                        if (e.Flag != 0)
                            throw new NotSupportedException("Стиснений запис #" + i + " не підтримується при перепакуванні.");
                        fs.Seek((long)e.Offset, SeekOrigin.Begin);
                        byte[] buf = new byte[(int)e.Size];
                        ReadExact(fs, buf, 0, buf.Length);
                        items[i] = buf;
                    }
                }
            }

            ulong tableEnd = 32UL + (ulong)count * 32UL;
            ulong cur = AlignUp(tableEnd, Align);
            LnkEntry[] newEntries = new LnkEntry[count];
            uint[] newSizes = new uint[count];
            for (int i = 0; i < count; i++)
            {
                ulong sz = (ulong)items[i].Length;
                newEntries[i].Offset = cur;
                newEntries[i].ZSize = sz;
                newEntries[i].Size = sz;
                newEntries[i].Flag = 0;
                newSizes[i] = (uint)sz;
                cur = AlignUp(cur + sz, Align);
            }
            ulong totalSize = cur;

            string tmpLnk = outLnkPath + ".uktmp";
            using (FileStream fs = new FileStream(tmpLnk, FileMode.Create, FileAccess.Write, FileShare.None))
            using (BinaryWriter bw = new BinaryWriter(fs))
            {
                bw.Write(Encoding.ASCII.GetBytes("K300"));
                bw.Write(Zero);
                bw.Write((ulong)count);
                bw.Write(totalSize);
                bw.Write(Align);
                for (int i = 0; i < count; i++)
                {
                    bw.Write(newEntries[i].Offset);
                    bw.Write(newEntries[i].ZSize);
                    bw.Write(newEntries[i].Size);
                    bw.Write(newEntries[i].Flag);
                }

                if (count > 0 && (ulong)fs.Position < newEntries[0].Offset)
                {
                    WriteZeros(fs, (long)(newEntries[0].Offset - (ulong)fs.Position));
                }

                for (int i = 0; i < count; i++)
                {
                    bw.Write(items[i]);
                    ulong end = newEntries[i].Offset + newEntries[i].Size;
                    ulong padEnd = AlignUp(end, Align);
                    if (padEnd > end)
                        WriteZeros(fs, (long)(padEnd - end));
                }
            }

            ReplaceFileAtomic(tmpLnk, outLnkPath);

            if (!string.IsNullOrEmpty(origLoadInf) && !string.IsNullOrEmpty(outLoadInf))
            {
                UpdateLoadInf(origLoadInf, outLoadInf, newSizes);
            }
        }

        private static void WriteZeros(Stream fs, long count)
        {
            byte[] zeros = new byte[Math.Min(count, 65536)];
            long rem = count;
            while (rem > 0)
            {
                int chunk = (int)Math.Min(rem, zeros.Length);
                fs.Write(zeros, 0, chunk);
                rem -= chunk;
            }
        }

        public static void UpdateLoadInf(string origPath, string outPath, uint[] newSizes)
        {
            byte[] data = File.ReadAllBytes(origPath);
            uint count = BitConverter.ToUInt32(data, 0);
            if ((int)count != newSizes.Length)
                throw new InvalidDataException("Кількість записів load_inf (" + count + ") не збігається з архівом (" + newSizes.Length + ").");

            byte[] outBuf = new byte[data.Length];
            Buffer.BlockCopy(data, 0, outBuf, 0, data.Length);
            for (int i = 0; i < (int)count; i++)
            {
                int recOff = 4 + i * 12;
                uint recIdx = BitConverter.ToUInt32(data, recOff);
                if (recIdx != (uint)i)
                    throw new InvalidDataException("Неочікуваний індекс у load_inf: " + recIdx);
                byte[] szBytes = BitConverter.GetBytes(newSizes[i]);
                Buffer.BlockCopy(szBytes, 0, outBuf, recOff + 4, 4);
            }

            string tmp = outPath + ".uktmp";
            File.WriteAllBytes(tmp, outBuf);
            ReplaceFileAtomic(tmp, outPath);
        }

        public static void ReplaceFileAtomic(string tempFile, string destFile)
        {
            string dir = Path.GetDirectoryName(destFile);
            if (!string.IsNullOrEmpty(dir) && !Directory.Exists(dir))
                Directory.CreateDirectory(dir);
            if (File.Exists(destFile))
                File.Delete(destFile);
            File.Move(tempFile, destFile);
        }
    }

    internal static class NiohFormats
    {
        private const int GlyphSlotBytes = 800;

        public static bool IsG1nPatchedWithUkrainian(byte[] fontData)
        {
            if (fontData == null || fontData.Length < 0x20064) return false;
            // Check Cyrillic capital 'І' (U+0406) and 'Ї' (U+0407) in the 65536-entry uint16 table at 0x64
            ushort gidI = BitConverter.ToUInt16(fontData, 0x64 + 0x0406 * 2);
            ushort gidYi = BitConverter.ToUInt16(fontData, 0x64 + 0x0407 * 2);
            return gidI != 0 && gidYi != 0;
        }

        public static byte[] PatchG1nFont(byte[] orig, FontEntryPatch patch)
        {
            if (orig.Length < 0x20064)
                throw new InvalidDataException("Пошкоджений G1N-шрифт (надто малий розмір).");

            uint fsz = BitConverter.ToUInt32(orig, 8);
            uint hdrSz = BitConverter.ToUInt32(orig, 12);
            uint unk1 = BitConverter.ToUInt32(orig, 16);
            uint dataOff = BitConverter.ToUInt32(orig, 20);
            uint unk2 = BitConverter.ToUInt32(orig, 24);
            uint unk3 = BitConverter.ToUInt32(orig, 28);
            uint palOff = BitConverter.ToUInt32(orig, 32);

            int nglyphs = (int)((dataOff - 0x20064U) / 12U);
            ushort[] tbl = new ushort[65536];
            for (int i = 0; i < 65536; i++)
                tbl[i] = BitConverter.ToUInt16(orig, 0x64 + i * 2);

            int added = patch.Glyphs.Count;
            byte[] extraDescs = new byte[added * 12];
            byte[] extraBmps = new byte[added * GlyphSlotBytes];

            for (int k = 0; k < added; k++)
            {
                FontGlyphPatch g = patch.Glyphs[k];
                int gid = nglyphs + k;
                tbl[g.Codepoint] = (ushort)gid;
                uint boff = (uint)(gid * GlyphSlotBytes);

                Buffer.BlockCopy(g.Desc8, 0, extraDescs, k * 12, 8);
                byte[] boffBytes = BitConverter.GetBytes(boff);
                Buffer.BlockCopy(boffBytes, 0, extraDescs, k * 12 + 8, 4);
                Buffer.BlockCopy(g.Bitmap, 0, extraBmps, k * GlyphSlotBytes, GlyphSlotBytes);
            }

            uint newDataOff = dataOff + (uint)(added * 12);
            uint newFsz = fsz + (uint)(added * 12) + (uint)(added * GlyphSlotBytes);

            using (MemoryStream ms = new MemoryStream((int)newFsz))
            using (BinaryWriter bw = new BinaryWriter(ms))
            {
                bw.Write(orig, 0, 8); // magic
                bw.Write(newFsz);
                bw.Write(hdrSz);
                bw.Write(unk1);
                bw.Write(newDataOff);
                bw.Write(unk2);
                bw.Write(unk3);
                bw.Write(palOff);
                bw.Write(orig, 0x24, 0x40); // palette
                for (int i = 0; i < 65536; i++)
                    bw.Write(tbl[i]);
                bw.Write(orig, 0x20064, (int)(dataOff - 0x20064U));
                bw.Write(extraDescs);
                bw.Write(orig, (int)dataOff, orig.Length - (int)dataOff);
                bw.Write(extraBmps);

                byte[] result = ms.ToArray();
                if (result.Length != (int)newFsz)
                    throw new InvalidOperationException("Невідповідність розміру G1N після патчу.");
                return result;
            }
        }

        private static int Align16(int n)
        {
            return (n + 15) & ~15;
        }

        public static List<List<string>> ParseMsgBin(byte[] data)
        {
            int subcnt = (int)BitConverter.ToUInt32(data, 0);
            List<List<string>> subtables = new List<List<string>>(subcnt);
            for (int si = 0; si < subcnt; si++)
            {
                int so = (int)BitConverter.ToUInt32(data, 4 + si * 4);
                int scnt = (int)BitConverter.ToUInt32(data, so);
                List<string> strs = new List<string>(scnt);
                if (scnt == 0)
                {
                    subtables.Add(strs);
                    continue;
                }
                for (int idx = 0; idx < scnt; idx++)
                {
                    int sto = (int)BitConverter.ToUInt32(data, so + 4 + idx * 4);
                    if (sto == 0)
                    {
                        strs.Add(null);
                    }
                    else
                    {
                        int pos = so + sto;
                        int end = pos;
                        while (end + 1 < data.Length && (data[end] != 0 || data[end + 1] != 0))
                            end += 2;
                        strs.Add(Encoding.Unicode.GetString(data, pos, end - pos));
                    }
                }
                subtables.Add(strs);
            }
            return subtables;
        }

        public static byte[] BuildMsgBin(List<List<string>> subtables)
        {
            int subcnt = subtables.Count;
            int hdrSize = Align16(4 + subcnt * 4);
            List<byte[]> subBlobs = new List<byte[]>(subcnt);

            for (int si = 0; si < subcnt; si++)
            {
                List<string> strs = subtables[si];
                int scnt = strs.Count;
                if (scnt == 0)
                {
                    subBlobs.Add(new byte[16]);
                    continue;
                }
                int shdrSize = Align16(4 + scnt * 4);
                int[] offs = new int[scnt];
                using (MemoryStream body = new MemoryStream())
                {
                    for (int idx = 0; idx < scnt; idx++)
                    {
                        string s = strs[idx];
                        if (s == null)
                        {
                            offs[idx] = 0;
                        }
                        else
                        {
                            offs[idx] = shdrSize + (int)body.Length;
                            byte[] raw = Encoding.Unicode.GetBytes(s);
                            body.Write(raw, 0, raw.Length);
                            body.WriteByte(0);
                            body.WriteByte(0);
                            int pad = Align16((int)body.Length) - (int)body.Length;
                            for (int p = 0; p < pad; p++) body.WriteByte(0);
                        }
                    }

                    byte[] bodyBytes = body.ToArray();
                    byte[] blob = new byte[shdrSize + bodyBytes.Length];
                    Buffer.BlockCopy(BitConverter.GetBytes((uint)scnt), 0, blob, 0, 4);
                    for (int idx = 0; idx < scnt; idx++)
                        Buffer.BlockCopy(BitConverter.GetBytes((uint)offs[idx]), 0, blob, 4 + idx * 4, 4);
                    Buffer.BlockCopy(bodyBytes, 0, blob, shdrSize, bodyBytes.Length);
                    subBlobs.Add(blob);
                }
            }

            int total = hdrSize;
            int[] suboffs = new int[subcnt];
            for (int si = 0; si < subcnt; si++)
            {
                suboffs[si] = total;
                total += subBlobs[si].Length;
            }

            byte[] outBuf = new byte[total];
            Buffer.BlockCopy(BitConverter.GetBytes((uint)subcnt), 0, outBuf, 0, 4);
            for (int si = 0; si < subcnt; si++)
                Buffer.BlockCopy(BitConverter.GetBytes((uint)suboffs[si]), 0, outBuf, 4 + si * 4, 4);
            for (int si = 0; si < subcnt; si++)
                Buffer.BlockCopy(subBlobs[si], 0, outBuf, suboffs[si], subBlobs[si].Length);

            return outBuf;
        }

        public static byte[] PatchTlskBlob(byte[] orig, SpritePackPatch pack)
        {
            string magic = Encoding.ASCII.GetString(orig, 0, 8);
            if (magic != "TLSK3100")
                throw new InvalidDataException("Очікувався TLSK3100, отримано: " + magic);

            uint tblSz = BitConverter.ToUInt32(orig, 16);
            uint nameSz = BitConverter.ToUInt32(orig, 20);
            uint tcnt = BitConverter.ToUInt32(orig, 24);

            int offTbl = 0x40 + (int)tblSz;
            uint[] texOffs = new uint[tcnt];
            for (int k = 0; k < (int)tcnt; k++)
                texOffs[k] = BitConverter.ToUInt32(orig, offTbl + k * 20);

            int nameStart = offTbl + (int)tcnt * 20;
            string allNames = Encoding.ASCII.GetString(orig, nameStart, (int)nameSz);
            string[] names = allNames.Split('\0');

            Dictionary<string, SpriteItemPatch> byName = new Dictionary<string, SpriteItemPatch>(StringComparer.Ordinal);
            for (int i = 0; i < pack.Sprites.Count; i++)
                byName[pack.Sprites[i].Name] = pack.Sprites[i];

            byte[] outBuf = new byte[orig.Length];
            Buffer.BlockCopy(orig, 0, outBuf, 0, orig.Length);

            int replaced = 0;
            for (int k = 0; k < (int)tcnt; k++)
            {
                string nm = (k < names.Length) ? names[k] : ("tex_" + k);
                SpriteItemPatch spr;
                if (!byName.TryGetValue(nm, out spr))
                    continue;

                int toff = (int)texOffs[k];
                uint fmt = BitConverter.ToUInt32(orig, toff);
                ushort w = BitConverter.ToUInt16(orig, toff + 4);
                ushort h = BitConverter.ToUInt16(orig, toff + 6);
                uint dataSz = BitConverter.ToUInt32(orig, toff + 0x1C);
                int dataOff = toff + 0x48;

                if (fmt != 3 || w != spr.Width || h != spr.Height || (int)dataSz != spr.Dxt5Data.Length)
                    throw new InvalidDataException(string.Format(
                        "Невідповідність спрайту {0} у пакеті [{1}]: очікувалось {2}x{3} ({4} Б), знайдено {5}x{6} ({7} Б, fmt={8}).",
                        nm, pack.EntryIndex, spr.Width, spr.Height, spr.Dxt5Data.Length, w, h, dataSz, fmt));

                Buffer.BlockCopy(spr.Dxt5Data, 0, outBuf, dataOff, spr.Dxt5Data.Length);
                replaced++;
            }

            if (replaced != pack.Sprites.Count)
                throw new InvalidDataException(string.Format(
                    "У пакеті archive_13[{0}] знайдено лише {1} із {2} спрайтів.",
                    pack.EntryIndex, replaced, pack.Sprites.Count));

            return outBuf;
        }
    }

    // =========================================================================
    // Game Path Detection & Safe Install / Restore Engine
    // =========================================================================

    internal enum InstallState
    {
        InvalidDirectory,
        NotInstalled,
        InstalledWithBackup,
        InstalledWithoutBackup
    }

    internal static class PatchEngine
    {
        public const string BackupFolderName = "_ukrainizer_backup";
        public const string DevBackupFolderName = @"ukrainizer\backup";

        public static readonly string[] CoreRelFiles = new string[]
        {
            @"archive\archive_05.lnk",
            @"archive\load_inf_05.bin",
            @"archive\archive_19.lnk",
            @"archive\load_inf_19.bin"
        };

        public static readonly int[] Archive13Entries = new int[]
        {
            1985, 1492, 2727, 2176, 280, 1967
        };

        public static bool IsValidGameDirectory(string dir)
        {
            if (string.IsNullOrEmpty(dir) || !Directory.Exists(dir)) return false;
            return File.Exists(Path.Combine(dir, @"archive\archive_05.lnk"))
                && File.Exists(Path.Combine(dir, @"archive\archive_19.lnk"))
                && File.Exists(Path.Combine(dir, @"archive\archive_13.lnk"));
        }

        public static bool IsGameRunning()
        {
            try
            {
                if (Process.GetProcessesByName("nioh").Length > 0) return true;
                if (Process.GetProcessesByName("nioh_launcher").Length > 0) return true;
            }
            catch { }
            return false;
        }

        public static List<string> FindLauncherStringFiles(string gameDir)
        {
            List<string> found = new List<string>();
            string strDir = Path.Combine(gameDir, @"launcher_data\bin\string");
            if (Directory.Exists(strDir))
            {
                string[] files = Directory.GetFiles(strDir, "mes_*_rus.bin");
                for (int i = 0; i < files.Length; i++)
                {
                    string rel = files[i].Substring(gameDir.Length).TrimStart('\\', '/');
                    found.Add(rel);
                }
            }
            return found;
        }

        public static string FindExistingBackupDir(string gameDir)
        {
            string b1 = Path.Combine(gameDir, BackupFolderName);
            if (HasCompleteBackup(b1)) return b1;
            string b2 = Path.Combine(gameDir, DevBackupFolderName);
            if (HasCompleteBackup(b2)) return b2;
            return null;
        }

        public static bool HasCompleteBackup(string backupDir)
        {
            if (string.IsNullOrEmpty(backupDir) || !Directory.Exists(backupDir)) return false;
            for (int i = 0; i < CoreRelFiles.Length; i++)
            {
                if (!File.Exists(Path.Combine(backupDir, CoreRelFiles[i])))
                    return false;
            }
            for (int i = 0; i < Archive13Entries.Length; i++)
            {
                if (!File.Exists(Path.Combine(backupDir, @"archive_13\entry_" + Archive13Entries[i] + ".bin")))
                    return false;
            }
            return true;
        }

        public static InstallState GetInstallState(string gameDir)
        {
            if (!IsValidGameDirectory(gameDir))
                return InstallState.InvalidDirectory;

            bool patched = false;
            try
            {
                LnkArchive arc05 = new LnkArchive(Path.Combine(gameDir, @"archive\archive_05.lnk"));
                byte[] font4 = arc05.ReadEntry(4);
                patched = NiohFormats.IsG1nPatchedWithUkrainian(font4);
            }
            catch
            {
                return InstallState.InvalidDirectory;
            }

            if (!patched)
                return InstallState.NotInstalled;

            string bak = FindExistingBackupDir(gameDir);
            return (bak != null) ? InstallState.InstalledWithBackup : InstallState.InstalledWithoutBackup;
        }

        public static string AutoDetectGameDirectory()
        {
            List<string> candidates = new List<string>();

            // 1. Directory containing this installer (or parent)
            try
            {
                string exeDir = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
                if (!string.IsNullOrEmpty(exeDir))
                {
                    candidates.Add(exeDir);
                    DirectoryInfo p1 = Directory.GetParent(exeDir);
                    if (p1 != null)
                    {
                        candidates.Add(p1.FullName);
                        if (p1.Parent != null) candidates.Add(p1.Parent.FullName);
                    }
                }
            }
            catch { }

            // 2. Steam Registry + libraryfolders.vdf
            foreach (string steamRoot in GetSteamRoots())
            {
                candidates.Add(Path.Combine(steamRoot, @"steamapps\common\Nioh"));
                string vdfPath = Path.Combine(steamRoot, @"steamapps\libraryfolders.vdf");
                if (File.Exists(vdfPath))
                {
                    try
                    {
                        string vdf = File.ReadAllText(vdfPath, Encoding.UTF8);
                        MatchCollection mc = Regex.Matches(vdf, "\"path\"\\s+\"([^\"]+)\"", RegexOptions.IgnoreCase);
                        foreach (Match m in mc)
                        {
                            string libPath = m.Groups[1].Value.Replace(@"\\", @"\");
                            candidates.Add(Path.Combine(libPath, @"steamapps\common\Nioh"));
                        }
                    }
                    catch { }
                }
            }

            // 3. Epic Games Store manifests
            try
            {
                string epicDir = Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData),
                    @"Epic\EpicGamesLauncher\Data\Manifests");
                if (Directory.Exists(epicDir))
                {
                    foreach (string itemFile in Directory.GetFiles(epicDir, "*.item"))
                    {
                        try
                        {
                            string txt = File.ReadAllText(itemFile, Encoding.UTF8);
                            if (txt.IndexOf("Nioh", StringComparison.OrdinalIgnoreCase) >= 0)
                            {
                                Match m = Regex.Match(txt, "\"InstallLocation\"\\s*:\\s*\"([^\"]+)\"", RegexOptions.IgnoreCase);
                                if (m.Success)
                                {
                                    string loc = m.Groups[1].Value.Replace(@"\\", @"\").Replace("/", @"\");
                                    candidates.Add(loc);
                                }
                            }
                        }
                        catch { }
                    }
                }
            }
            catch { }

            // 4. Common fallbacks across drives
            string[] drives = new string[] { "C", "D", "E", "F", "G" };
            string[] suffixes = new string[]
            {
                @":\Program Files (x86)\Steam\steamapps\common\Nioh",
                @":\Program Files\Steam\steamapps\common\Nioh",
                @":\SteamLibrary\steamapps\common\Nioh",
                @":\Games\SteamLibrary\steamapps\common\Nioh",
                @":\Games\Nioh",
                @":\Program Files\Epic Games\NiohCompleteEdition",
                @":\Epic Games\NiohCompleteEdition"
            };
            for (int d = 0; d < drives.Length; d++)
                for (int s = 0; s < suffixes.Length; s++)
                    candidates.Add(drives[d] + suffixes[s]);

            for (int i = 0; i < candidates.Count; i++)
            {
                if (IsValidGameDirectory(candidates[i]))
                    return Path.GetFullPath(candidates[i]);
            }
            return "";
        }

        private static List<string> GetSteamRoots()
        {
            List<string> roots = new List<string>();
            try
            {
                using (RegistryKey k = Registry.CurrentUser.OpenSubKey(@"Software\Valve\Steam"))
                {
                    if (k != null)
                    {
                        string v = k.GetValue("SteamPath") as string;
                        if (!string.IsNullOrEmpty(v)) roots.Add(v.Replace('/', '\\'));
                    }
                }
            }
            catch { }
            try
            {
                using (RegistryKey k = Registry.LocalMachine.OpenSubKey(@"SOFTWARE\WOW6432Node\Valve\Steam"))
                {
                    if (k != null)
                    {
                        string v = k.GetValue("InstallPath") as string;
                        if (!string.IsNullOrEmpty(v)) roots.Add(v.Replace('/', '\\'));
                    }
                }
            }
            catch { }
            try
            {
                using (RegistryKey k = Registry.LocalMachine.OpenSubKey(@"SOFTWARE\Valve\Steam"))
                {
                    if (k != null)
                    {
                        string v = k.GetValue("InstallPath") as string;
                        if (!string.IsNullOrEmpty(v)) roots.Add(v.Replace('/', '\\'));
                    }
                }
            }
            catch { }
            return roots;
        }

        public static void Install(string gameDir, Action<int, string> report)
        {
            if (!IsValidGameDirectory(gameDir))
                throw new DirectoryNotFoundException("У вказаній теці не знайдено файлів Nioh (archive\\archive_05.lnk, archive_13.lnk, archive_19.lnk).");
            if (IsGameRunning())
                throw new InvalidOperationException("Гра Nioh або лаунчер зараз запущені. Закрийте їх перед встановленням.");

            report(2, "Завантаження пакету української локалізації...");
            UkPatchPayload payload = UkPatchPayload.LoadEmbedded();
            report(8, string.Format("Пакет v{0} завантажено ({1:N0} рядки, 5 шрифтів, 126 графічних текстур).",
                payload.Version, payload.TotalStrings));

            // Step 1: Prepare untouched originals backup
            report(12, "Перевірка та створення резервної копії оригінальних файлів...");
            string backupDir = Path.Combine(gameDir, BackupFolderName);
            List<string> launcherFiles = FindLauncherStringFiles(gameDir);

            InstallState state = GetInstallState(gameDir);
            if (!HasCompleteBackup(backupDir))
            {
                string devBak = Path.Combine(gameDir, DevBackupFolderName);
                if (state != InstallState.NotInstalled)
                {
                    if (HasCompleteBackup(devBak))
                    {
                        report(15, "Знайдено існуючий бекап (ukrainizer\\backup), копіювання в " + BackupFolderName + "...");
                        CopyBackupTree(devBak, backupDir, launcherFiles);
                    }
                    else
                    {
                        throw new InvalidOperationException(
                            "Схоже, гра вже містить патчені шрифти, але резервну копію оригіналів не знайдено.\r\n" +
                            "Будь ласка, виконайте перевірку цілісності файлів у Steam / Epic Games Store, а потім запустіть інсталятор знову.");
                    }
                }
                else
                {
                    CreateFreshBackup(gameDir, backupDir, launcherFiles, report);
                }
            }
            else
            {
                // Ensure launcher backup exists if missing
                for (int i = 0; i < launcherFiles.Count; i++)
                {
                    string bakLf = Path.Combine(backupDir, launcherFiles[i]);
                    if (!File.Exists(bakLf) && state == InstallState.NotInstalled)
                    {
                        Directory.CreateDirectory(Path.GetDirectoryName(bakLf));
                        File.Copy(Path.Combine(gameDir, launcherFiles[i]), bakLf, false);
                    }
                }
                report(20, "Резервна копія оригіналів уже існує — використовуємо недоторкані оригінали.");
            }

            // Step 2: Patch Fonts (archive_05.lnk + load_inf_05.bin)
            report(25, "1/4 Патч шрифтів archive_05.lnk (додавання І, і, Ї, ї, Є, є, Ґ, ґ)...");
            string bak05 = Path.Combine(backupDir, @"archive\archive_05.lnk");
            string bakInf05 = Path.Combine(backupDir, @"archive\load_inf_05.bin");
            LnkArchive arc05 = new LnkArchive(bak05);
            Dictionary<int, byte[]> fontRepl = new Dictionary<int, byte[]>();
            for (int i = 0; i < payload.Fonts.Count; i++)
            {
                FontEntryPatch fe = payload.Fonts[i];
                byte[] origFont = arc05.ReadEntry(fe.EntryIndex);
                fontRepl[fe.EntryIndex] = NiohFormats.PatchG1nFont(origFont, fe);
            }
            arc05.Repack(
                Path.Combine(gameDir, @"archive\archive_05.lnk"),
                fontRepl,
                bakInf05,
                Path.Combine(gameDir, @"archive\load_inf_05.bin"));
            report(42, "   [OK] Усі 5 кириличних шрифтів оновлено.");

            // Step 3: Patch Texts (archive_19.lnk + load_inf_19.bin + launcher strings)
            report(46, "2/4 Патч 18 текстових таблиць archive_19.lnk (13 473 рядки)...");
            string bak19 = Path.Combine(backupDir, @"archive\archive_19.lnk");
            string bakInf19 = Path.Combine(backupDir, @"archive\load_inf_19.bin");
            LnkArchive arc19 = new LnkArchive(bak19);
            Dictionary<int, byte[]> textRepl = new Dictionary<int, byte[]>();
            byte[] launcherBlob = null;

            for (int i = 0; i < payload.Tables.Count; i++)
            {
                TextTablePatch tb = payload.Tables[i];
                byte[] origMsg = arc19.ReadEntry(tb.EntryIndex);
                List<List<string>> subs = NiohFormats.ParseMsgBin(origMsg);
                for (int j = 0; j < tb.Items.Count; j++)
                {
                    TextItemPatch it = tb.Items[j];
                    if (it.Sub < subs.Count && it.Id < subs[it.Sub].Count)
                        subs[it.Sub][it.Id] = it.Text;
                }
                byte[] rebuilt = NiohFormats.BuildMsgBin(subs);
                textRepl[tb.EntryIndex] = rebuilt;
                if (tb.EntryIndex == 264)
                    launcherBlob = rebuilt;
            }
            arc19.Repack(
                Path.Combine(gameDir, @"archive\archive_19.lnk"),
                textRepl,
                bakInf19,
                Path.Combine(gameDir, @"archive\load_inf_19.bin"));
            report(68, "   [OK] Текстові таблиці гри оновлено.");

            // Step 3b: Launcher strings
            report(72, "3/4 Оновлення тексту лаунчера...");
            if (launcherBlob != null && launcherFiles.Count > 0)
            {
                for (int i = 0; i < launcherFiles.Count; i++)
                {
                    string dst = Path.Combine(gameDir, launcherFiles[i]);
                    string tmp = dst + ".uktmp";
                    File.WriteAllBytes(tmp, launcherBlob);
                    LnkArchive.ReplaceFileAtomic(tmp, dst);
                    report(74, "   [OK] Оновлено " + launcherFiles[i]);
                }
            }
            else
            {
                report(74, "   [INFO] Файл лаунчера mes_*_rus.bin відсутній (пропущено).");
            }

            // Step 4: Patch archive_13.lnk UI Sprites in-place
            report(76, "4/4 Патч графічних текстур меню, босів та місій (archive_13.lnk)...");
            string arc13Path = Path.Combine(gameDir, @"archive\archive_13.lnk");
            LnkArchive arc13 = new LnkArchive(arc13Path);
            Dictionary<int, byte[]> patched13 = new Dictionary<int, byte[]>();

            for (int i = 0; i < payload.SpritePacks.Count; i++)
            {
                SpritePackPatch sp = payload.SpritePacks[i];
                string bakPackPath = Path.Combine(backupDir, @"archive_13\entry_" + sp.EntryIndex + ".bin");
                byte[] origPack = File.ReadAllBytes(bakPackPath);
                byte[] newPack = NiohFormats.PatchTlskBlob(origPack, sp);
                LnkEntry ent = arc13.Entries[sp.EntryIndex];
                if (ent.Flag != 0 || (ulong)newPack.Length != ent.Size)
                    throw new InvalidOperationException("Невідповідність розміру запису archive_13[" + sp.EntryIndex + "].");
                patched13[sp.EntryIndex] = newPack;
                string sprWord = (sp.Sprites.Count % 10 == 1 && sp.Sprites.Count % 100 != 11) ? "текстуру"
                    : ((sp.Sprites.Count % 10 >= 2 && sp.Sprites.Count % 10 <= 4 && (sp.Sprites.Count % 100 < 12 || sp.Sprites.Count % 100 > 14)) ? "текстури" : "текстур");
                report(78 + (i + 1) * 3, string.Format("   Пакет [{0}]: {1} {2} підготовлено.", sp.EntryIndex, sp.Sprites.Count, sprWord));
            }

            using (FileStream fs = new FileStream(arc13Path, FileMode.Open, FileAccess.ReadWrite, FileShare.None))
            {
                foreach (KeyValuePair<int, byte[]> kv in patched13)
                {
                    LnkEntry ent = arc13.Entries[kv.Key];
                    fs.Seek((long)ent.Offset, SeekOrigin.Begin);
                    fs.Write(kv.Value, 0, kv.Value.Length);
                }
                fs.Flush(true);
            }

            report(100, "Готово! Українізатор Nioh: Complete Edition (v" + payload.Version + ") успішно встановлено!");
        }

        private static void CreateFreshBackup(string gameDir, string backupDir, List<string> launcherFiles, Action<int, string> report)
        {
            Directory.CreateDirectory(Path.Combine(backupDir, "archive"));
            Directory.CreateDirectory(Path.Combine(backupDir, "archive_13"));

            for (int i = 0; i < CoreRelFiles.Length; i++)
            {
                string src = Path.Combine(gameDir, CoreRelFiles[i]);
                string dst = Path.Combine(backupDir, CoreRelFiles[i]);
                File.Copy(src, dst, true);
            }
            for (int i = 0; i < launcherFiles.Count; i++)
            {
                string src = Path.Combine(gameDir, launcherFiles[i]);
                string dst = Path.Combine(backupDir, launcherFiles[i]);
                Directory.CreateDirectory(Path.GetDirectoryName(dst));
                File.Copy(src, dst, true);
            }

            LnkArchive arc13 = new LnkArchive(Path.Combine(gameDir, @"archive\archive_13.lnk"));
            for (int i = 0; i < Archive13Entries.Length; i++)
            {
                int idx = Archive13Entries[i];
                byte[] origPack = arc13.ReadEntry(idx);
                File.WriteAllBytes(Path.Combine(backupDir, @"archive_13\entry_" + idx + ".bin"), origPack);
            }

            report(22, "   [OK] Створено безпечну резервну копію в " + BackupFolderName + "\\");
        }

        private static void CopyBackupTree(string srcDir, string dstDir, List<string> launcherFiles)
        {
            Directory.CreateDirectory(Path.Combine(dstDir, "archive"));
            Directory.CreateDirectory(Path.Combine(dstDir, "archive_13"));
            for (int i = 0; i < CoreRelFiles.Length; i++)
                File.Copy(Path.Combine(srcDir, CoreRelFiles[i]), Path.Combine(dstDir, CoreRelFiles[i]), true);
            for (int i = 0; i < launcherFiles.Count; i++)
            {
                string sf = Path.Combine(srcDir, launcherFiles[i]);
                if (File.Exists(sf))
                {
                    string df = Path.Combine(dstDir, launcherFiles[i]);
                    Directory.CreateDirectory(Path.GetDirectoryName(df));
                    File.Copy(sf, df, true);
                }
            }
            for (int i = 0; i < Archive13Entries.Length; i++)
            {
                string rel = @"archive_13\entry_" + Archive13Entries[i] + ".bin";
                File.Copy(Path.Combine(srcDir, rel), Path.Combine(dstDir, rel), true);
            }
        }

        public static void Restore(string gameDir, Action<int, string> report)
        {
            if (!IsValidGameDirectory(gameDir))
                throw new DirectoryNotFoundException("У вказаній теці не знайдено файлів Nioh.");
            if (IsGameRunning())
                throw new InvalidOperationException("Гра Nioh або лаунчер зараз запущені. Закрийте їх перед відновленням.");

            string backupDir = FindExistingBackupDir(gameDir);
            if (backupDir == null)
                throw new DirectoryNotFoundException("Резервну копію оригінальних файлів не знайдено. Скористайтеся перевіркою цілісності файлів у Steam / Epic Games Store.");

            report(10, "Відновлення оригінальних архівів із " + backupDir + "...");
            for (int i = 0; i < CoreRelFiles.Length; i++)
            {
                string src = Path.Combine(backupDir, CoreRelFiles[i]);
                string dst = Path.Combine(gameDir, CoreRelFiles[i]);
                File.Copy(src, dst, true);
                report(20 + i * 12, "   [ВІДНОВЛЕНО] " + CoreRelFiles[i]);
            }

            List<string> launcherFiles = FindLauncherStringFiles(gameDir);
            for (int i = 0; i < launcherFiles.Count; i++)
            {
                string src = Path.Combine(backupDir, launcherFiles[i]);
                if (File.Exists(src))
                {
                    File.Copy(src, Path.Combine(gameDir, launcherFiles[i]), true);
                    report(68, "   [ВІДНОВЛЕНО] " + launcherFiles[i]);
                }
            }

            report(75, "Відновлення оригінальних текстур archive_13.lnk...");
            string arc13Path = Path.Combine(gameDir, @"archive\archive_13.lnk");
            LnkArchive arc13 = new LnkArchive(arc13Path);
            using (FileStream fs = new FileStream(arc13Path, FileMode.Open, FileAccess.ReadWrite, FileShare.None))
            {
                for (int i = 0; i < Archive13Entries.Length; i++)
                {
                    int idx = Archive13Entries[i];
                    byte[] origPack = File.ReadAllBytes(Path.Combine(backupDir, @"archive_13\entry_" + idx + ".bin"));
                    LnkEntry ent = arc13.Entries[idx];
                    if (ent.Flag != 0 || (ulong)origPack.Length != ent.Size)
                        throw new InvalidOperationException("Невідповідність розміру резервної копії archive_13[" + idx + "].");
                    fs.Seek((long)ent.Offset, SeekOrigin.Begin);
                    fs.Write(origPack, 0, origPack.Length);
                }
                fs.Flush(true);
            }
            report(95, "   [ВІДНОВЛЕНО] archive\\archive_13.lnk (6 пакетів).");

            // Remove installer's own _ukrainizer_backup folder (keep developer's ukrainizer\backup untouched)
            string ownBak = Path.Combine(gameDir, BackupFolderName);
            if (string.Equals(Path.GetFullPath(backupDir), Path.GetFullPath(ownBak), StringComparison.OrdinalIgnoreCase))
            {
                try { Directory.Delete(ownBak, true); } catch { }
            }

            report(100, "Готово! Оригінальні файли Nioh повністю відновлено.");
        }
    }

    // =========================================================================
    // Modern Nioh Dark-Gold WinForms GUI
    // =========================================================================

    internal sealed class MainForm : Form
    {
        private static readonly Color BgDark = Color.FromArgb(16, 18, 25);
        private static readonly Color BgCard = Color.FromArgb(24, 27, 37);
        private static readonly Color BorderSubtle = Color.FromArgb(52, 56, 72);
        private static readonly Color GoldAccent = Color.FromArgb(218, 178, 86);
        private static readonly Color GoldBright = Color.FromArgb(242, 208, 118);
        private static readonly Color CrimsonAccent = Color.FromArgb(158, 42, 42);
        private static readonly Color TextPrimary = Color.FromArgb(238, 236, 228);
        private static readonly Color TextMuted = Color.FromArgb(162, 166, 180);
        private static readonly Color StatusGreen = Color.FromArgb(92, 204, 126);
        private static readonly Color StatusAmber = Color.FromArgb(235, 188, 78);
        private static readonly Color StatusRed = Color.FromArgb(232, 92, 92);

        private TextBox _txtPath;
        private Button _btnBrowse;
        private Label _lblStatus;
        private ProgressBar _progress;
        private TextBox _txtLog;
        private Button _btnInstall;
        private Button _btnRestore;
        private Button _btnClose;
        private bool _busy;

        public MainForm()
        {
            Text = "Nioh: Complete Edition — Українізатор v1.0";
            ClientSize = new Size(640, 520);
            MinimumSize = new Size(640, 520);
            MaximumSize = new Size(640, 520);
            FormBorderStyle = FormBorderStyle.FixedSingle;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = BgDark;
            ForeColor = TextPrimary;
            Font = new Font("Segoe UI", 9.5f, FontStyle.Regular);

            try { Icon = Icon.ExtractAssociatedIcon(Assembly.GetExecutingAssembly().Location); }
            catch { }

            BuildUi();

            string detected = PatchEngine.AutoDetectGameDirectory();
            if (!string.IsNullOrEmpty(detected))
            {
                _txtPath.Text = detected;
                AppendLog("Автоматично знайдено теку гри: " + detected);
            }
            else
            {
                AppendLog("Автопошук не знайшов Nioh. Оберіть теку з грою кнопкою «Огляд...».");
            }
            RefreshState();
        }

        private void BuildUi()
        {
            // Header banner
            Panel header = new Panel();
            header.Dock = DockStyle.Top;
            header.Height = 92;
            header.Paint += delegate(object s, PaintEventArgs e)
            {
                Graphics g = e.Graphics;
                g.SmoothingMode = SmoothingMode.AntiAlias;
                using (LinearGradientBrush br = new LinearGradientBrush(
                    header.ClientRectangle, Color.FromArgb(28, 20, 24), Color.FromArgb(16, 18, 25), 90f))
                {
                    g.FillRectangle(br, header.ClientRectangle);
                }
                // Ukrainian subtle top accent line
                using (SolidBrush bBlue = new SolidBrush(Color.FromArgb(0, 91, 187)))
                    g.FillRectangle(bBlue, 0, 0, header.Width / 2, 3);
                using (SolidBrush bYellow = new SolidBrush(Color.FromArgb(255, 213, 0)))
                    g.FillRectangle(bYellow, header.Width / 2, 0, header.Width - header.Width / 2, 3);
                // Bottom gold divider
                using (Pen pGold = new Pen(Color.FromArgb(120, 218, 178, 86), 1f))
                    g.DrawLine(pGold, 0, header.Height - 1, header.Width, header.Height - 1);
            };
            Controls.Add(header);

            Label lblTitle = new Label();
            lblTitle.Text = "NIOH: COMPLETE EDITION — УКРАЇНІЗАТОР";
            lblTitle.Font = new Font("Georgia", 15f, FontStyle.Bold);
            lblTitle.ForeColor = GoldBright;
            lblTitle.BackColor = Color.Transparent;
            lblTitle.Location = new Point(22, 18);
            lblTitle.AutoSize = true;
            header.Controls.Add(lblTitle);

            Label lblSub = new Label();
            lblSub.Text = "v1.0 • 100% переклад (13 473 рядки + 3 DLC) • Нативні шрифти • 126 текстур • Система Коваленка";
            lblSub.Font = new Font("Segoe UI", 8.8f, FontStyle.Regular);
            lblSub.ForeColor = TextMuted;
            lblSub.BackColor = Color.Transparent;
            lblSub.Location = new Point(24, 54);
            lblSub.AutoSize = true;
            header.Controls.Add(lblSub);

            // Path selection card
            Panel pathCard = CreateCard(22, 108, 596, 94);
            Controls.Add(pathCard);

            Label lblPathCap = new Label();
            lblPathCap.Text = "Тека встановлення Nioh: Complete Edition (Steam або Epic Games Store):";
            lblPathCap.ForeColor = TextPrimary;
            lblPathCap.Location = new Point(14, 12);
            lblPathCap.AutoSize = true;
            pathCard.Controls.Add(lblPathCap);

            _txtPath = new TextBox();
            _txtPath.Location = new Point(14, 36);
            _txtPath.Size = new Size(466, 26);
            _txtPath.BackColor = Color.FromArgb(14, 16, 22);
            _txtPath.ForeColor = TextPrimary;
            _txtPath.BorderStyle = BorderStyle.FixedSingle;
            _txtPath.Font = new Font("Segoe UI", 9.5f);
            _txtPath.TextChanged += delegate { RefreshState(); };
            pathCard.Controls.Add(_txtPath);

            _btnBrowse = CreateFlatButton("Огляд...", Color.FromArgb(46, 52, 68), TextPrimary);
            _btnBrowse.Location = new Point(488, 35);
            _btnBrowse.Size = new Size(94, 28);
            _btnBrowse.Click += OnBrowseClick;
            pathCard.Controls.Add(_btnBrowse);

            _lblStatus = new Label();
            _lblStatus.Location = new Point(14, 68);
            _lblStatus.Size = new Size(568, 20);
            _lblStatus.Font = new Font("Segoe UI", 9f, FontStyle.Bold);
            pathCard.Controls.Add(_lblStatus);

            // Info tip box
            Panel tipCard = CreateCard(22, 212, 596, 62);
            Controls.Add(tipCard);

            Label lblTip = new Label();
            lblTip.Text =
                "Як активувати у грі: відкрийте SYSTEM → LANGUAGE SETTINGS → TEXT і оберіть Russian\r\n" +
                "(гра одразу перемкнеться на «Українська»). Оригінали зберігаються у _ukrainizer_backup.";
            lblTip.ForeColor = TextMuted;
            lblTip.Font = new Font("Segoe UI", 8.8f);
            lblTip.Location = new Point(14, 10);
            lblTip.Size = new Size(568, 44);
            tipCard.Controls.Add(lblTip);

            // Progress bar
            _progress = new ProgressBar();
            _progress.Location = new Point(22, 286);
            _progress.Size = new Size(596, 18);
            _progress.Minimum = 0;
            _progress.Maximum = 100;
            _progress.Style = ProgressBarStyle.Continuous;
            Controls.Add(_progress);

            // Log output
            _txtLog = new TextBox();
            _txtLog.Location = new Point(22, 314);
            _txtLog.Size = new Size(596, 134);
            _txtLog.Multiline = true;
            _txtLog.ReadOnly = true;
            _txtLog.ScrollBars = ScrollBars.Vertical;
            _txtLog.BackColor = Color.FromArgb(12, 14, 19);
            _txtLog.ForeColor = Color.FromArgb(208, 212, 224);
            _txtLog.BorderStyle = BorderStyle.FixedSingle;
            _txtLog.Font = new Font("Consolas", 8.8f);
            Controls.Add(_txtLog);

            // Bottom buttons
            _btnInstall = CreateFlatButton("Встановити українізатор", GoldAccent, Color.FromArgb(18, 16, 14));
            _btnInstall.Font = new Font("Segoe UI", 10f, FontStyle.Bold);
            _btnInstall.Location = new Point(22, 462);
            _btnInstall.Size = new Size(256, 40);
            _btnInstall.Click += OnInstallClick;
            Controls.Add(_btnInstall);

            _btnRestore = CreateFlatButton("Відновити оригінал", CrimsonAccent, TextPrimary);
            _btnRestore.Font = new Font("Segoe UI", 9.5f, FontStyle.Bold);
            _btnRestore.Location = new Point(290, 462);
            _btnRestore.Size = new Size(204, 40);
            _btnRestore.Click += OnRestoreClick;
            Controls.Add(_btnRestore);

            _btnClose = CreateFlatButton("Закрити", Color.FromArgb(42, 46, 58), TextPrimary);
            _btnClose.Location = new Point(506, 462);
            _btnClose.Size = new Size(112, 40);
            _btnClose.Click += delegate { Close(); };
            Controls.Add(_btnClose);
        }

        private Panel CreateCard(int x, int y, int w, int h)
        {
            Panel p = new Panel();
            p.Location = new Point(x, y);
            p.Size = new Size(w, h);
            p.BackColor = BgCard;
            p.Paint += delegate(object s, PaintEventArgs e)
            {
                using (Pen pen = new Pen(BorderSubtle, 1f))
                    e.Graphics.DrawRectangle(pen, 0, 0, p.Width - 1, p.Height - 1);
            };
            return p;
        }

        private Button CreateFlatButton(string text, Color bg, Color fg)
        {
            Button b = new Button();
            b.Text = text;
            b.BackColor = bg;
            b.ForeColor = fg;
            b.FlatStyle = FlatStyle.Flat;
            b.FlatAppearance.BorderSize = 0;
            b.Cursor = Cursors.Hand;
            return b;
        }

        private void OnBrowseClick(object sender, EventArgs e)
        {
            using (FolderBrowserDialog dlg = new FolderBrowserDialog())
            {
                dlg.Description = "Оберіть кореневу теку Nioh: Complete Edition (де лежить nioh.exe)";
                if (Directory.Exists(_txtPath.Text))
                    dlg.SelectedPath = _txtPath.Text;
                if (dlg.ShowDialog(this) == DialogResult.OK)
                {
                    _txtPath.Text = dlg.SelectedPath;
                }
            }
        }

        private void RefreshState()
        {
            if (_busy) return;
            string dir = _txtPath.Text.Trim();
            InstallState st = PatchEngine.GetInstallState(dir);
            switch (st)
            {
                case InstallState.InvalidDirectory:
                    _lblStatus.Text = "● Теку гри не знайдено (оберіть теку з nioh.exe та підтекою archive)";
                    _lblStatus.ForeColor = StatusRed;
                    _btnInstall.Enabled = false;
                    _btnInstall.Text = "Встановити українізатор";
                    _btnRestore.Enabled = false;
                    break;
                case InstallState.NotInstalled:
                    _lblStatus.Text = "● Оригінальна гра готова до встановлення українізатора";
                    _lblStatus.ForeColor = StatusAmber;
                    _btnInstall.Enabled = true;
                    _btnInstall.Text = "Встановити українізатор";
                    _btnRestore.Enabled = (PatchEngine.FindExistingBackupDir(dir) != null);
                    break;
                case InstallState.InstalledWithBackup:
                    _lblStatus.Text = "● Українізатор уже встановлено (резервну копію оригіналів збережено)";
                    _lblStatus.ForeColor = StatusGreen;
                    _btnInstall.Enabled = true;
                    _btnInstall.Text = "Оновити / Перевстановити";
                    _btnRestore.Enabled = true;
                    break;
                case InstallState.InstalledWithoutBackup:
                    _lblStatus.Text = "● Виявлено патчені шрифти без бекапу (перевірте файли гри у Steam/EGS)";
                    _lblStatus.ForeColor = StatusRed;
                    _btnInstall.Enabled = false;
                    _btnInstall.Text = "Встановити українізатор";
                    _btnRestore.Enabled = false;
                    break;
            }
        }

        private void SetBusy(bool busy)
        {
            _busy = busy;
            _txtPath.Enabled = !busy;
            _btnBrowse.Enabled = !busy;
            _btnInstall.Enabled = !busy;
            _btnRestore.Enabled = !busy;
            _btnClose.Enabled = !busy;
        }

        private void AppendLog(string line)
        {
            if (InvokeRequired)
            {
                BeginInvoke(new Action<string>(AppendLog), line);
                return;
            }
            if (_txtLog.TextLength > 0)
                _txtLog.AppendText("\r\n");
            _txtLog.AppendText(line);
        }

        private void ReportProgress(int pct, string msg)
        {
            if (InvokeRequired)
            {
                BeginInvoke(new Action<int, string>(ReportProgress), pct, msg);
                return;
            }
            if (pct >= 0 && pct <= 100) _progress.Value = pct;
            if (!string.IsNullOrEmpty(msg)) AppendLog(msg);
        }

        private void OnInstallClick(object sender, EventArgs e)
        {
            string dir = _txtPath.Text.Trim();
            SetBusy(true);
            _progress.Value = 0;
            _txtLog.Clear();
            AppendLog("Початок встановлення в: " + dir);

            Thread t = new Thread(delegate()
            {
                try
                {
                    PatchEngine.Install(dir, ReportProgress);
                    BeginInvoke(new Action(delegate()
                    {
                        SetBusy(false);
                        RefreshState();
                        MessageBox.Show(this,
                            "Українізатор Nioh: Complete Edition успішно встановлено!\r\n\r\n" +
                            "Як увімкнути українську у грі:\r\n" +
                            "Головне меню → SYSTEM → LANGUAGE SETTINGS → TEXT → Russian\r\n" +
                            "(після вибору інтерфейс одразу перемкнеться на «Українська»).\r\n\r\n" +
                            "Приємної гри!",
                            "Встановлення завершено",
                            MessageBoxButtons.OK,
                            MessageBoxIcon.Information);
                    }));
                }
                catch (Exception ex)
                {
                    BeginInvoke(new Action(delegate()
                    {
                        AppendLog("[ПОМИЛКА] " + ex.Message);
                        SetBusy(false);
                        RefreshState();
                        MessageBox.Show(this,
                            "Не вдалося встановити українізатор:\r\n\r\n" + ex.Message,
                            "Помилка встановлення",
                            MessageBoxButtons.OK,
                            MessageBoxIcon.Error);
                    }));
                }
            });
            t.IsBackground = true;
            t.Start();
        }

        private void OnRestoreClick(object sender, EventArgs e)
        {
            DialogResult dr = MessageBox.Show(this,
                "Відновити оригінальні файли гри Nioh та видалити українізатор?",
                "Підтвердження відновлення",
                MessageBoxButtons.YesNo,
                MessageBoxIcon.Question);
            if (dr != DialogResult.Yes) return;

            string dir = _txtPath.Text.Trim();
            SetBusy(true);
            _progress.Value = 0;
            _txtLog.Clear();
            AppendLog("Початок відновлення оригіналів у: " + dir);

            Thread t = new Thread(delegate()
            {
                try
                {
                    PatchEngine.Restore(dir, ReportProgress);
                    BeginInvoke(new Action(delegate()
                    {
                        SetBusy(false);
                        RefreshState();
                        MessageBox.Show(this,
                            "Оригінальні файли Nioh: Complete Edition повністю відновлено.",
                            "Відновлення завершено",
                            MessageBoxButtons.OK,
                            MessageBoxIcon.Information);
                    }));
                }
                catch (Exception ex)
                {
                    BeginInvoke(new Action(delegate()
                    {
                        AppendLog("[ПОМИЛКА] " + ex.Message);
                        SetBusy(false);
                        RefreshState();
                        MessageBox.Show(this,
                            "Не вдалося відновити оригінали:\r\n\r\n" + ex.Message,
                            "Помилка відновлення",
                            MessageBoxButtons.OK,
                            MessageBoxIcon.Error);
                    }));
                }
            });
            t.IsBackground = true;
            t.Start();
        }
    }

    // =========================================================================
    // Entry Point: Dual GUI + Silent CLI (LBK Launcher / Steam Deck Friendly)
    // =========================================================================

    internal static class Program
    {
        [DllImport("user32.dll")]
        private static extern bool SetProcessDPIAware();

        [DllImport("kernel32.dll")]
        private static extern bool AttachConsole(int dwProcessId);

        [STAThread]
        private static int Main(string[] args)
        {
            if (args != null && args.Length > 0)
            {
                return RunCli(args);
            }

            try { SetProcessDPIAware(); } catch { }
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new MainForm());
            return 0;
        }

        private static int RunCli(string[] args)
        {
            AttachConsole(-1);
            try { Console.OutputEncoding = Encoding.UTF8; } catch { }

            string mode = "";
            string gameDir = "";
            bool silent = false;

            for (int i = 0; i < args.Length; i++)
            {
                string a = args[i];
                string low = a.ToLowerInvariant();
                if (low == "--install" || low == "-i" || low == "/install")
                {
                    mode = "install";
                }
                else if (low == "--restore" || low == "--uninstall" || low == "-r" || low == "/uninstall")
                {
                    mode = "restore";
                }
                else if (low == "--status" || low == "-s")
                {
                    mode = "status";
                }
                else if (low == "--silent" || low == "/s" || low == "/verysilent" || low == "/quiet")
                {
                    silent = true;
                }
                else if (low.StartsWith("/d=") || low.StartsWith("--dir="))
                {
                    gameDir = a.Substring(a.IndexOf('=') + 1).Trim('"');
                }
                else if (low == "--help" || low == "-h" || low == "/?")
                {
                    PrintUsage();
                    return 0;
                }
                else if (!a.StartsWith("-") && !a.StartsWith("/") && string.IsNullOrEmpty(gameDir))
                {
                    gameDir = a.Trim('"');
                }
            }

            // Support Inno/NSIS style "/S /D=C:\Games\Nioh" directly as silent install
            if (string.IsNullOrEmpty(mode) && silent)
                mode = "install";

            if (string.IsNullOrEmpty(mode))
            {
                PrintUsage();
                return 1;
            }

            if (string.IsNullOrEmpty(gameDir))
                gameDir = PatchEngine.AutoDetectGameDirectory();

            Action<int, string> reporter = delegate(int pct, string msg)
            {
                if (!string.IsNullOrEmpty(msg))
                    Console.WriteLine(string.Format("[{0,3}%] {1}", pct, msg));
            };

            try
            {
                if (mode == "status")
                {
                    InstallState st = PatchEngine.GetInstallState(gameDir);
                    Console.WriteLine("GameDir: " + gameDir);
                    Console.WriteLine("State  : " + st.ToString());
                    return (st == InstallState.InvalidDirectory) ? 2 : 0;
                }
                else if (mode == "install")
                {
                    PatchEngine.Install(gameDir, reporter);
                    return 0;
                }
                else if (mode == "restore")
                {
                    PatchEngine.Restore(gameDir, reporter);
                    return 0;
                }
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine("[ERROR] " + ex.Message);
                return 1;
            }
            return 0;
        }

        private static void PrintUsage()
        {
            Console.WriteLine("Nioh: Complete Edition — Українізатор v1.0");
            Console.WriteLine("Використання:");
            Console.WriteLine("  Nioh_UK_Installer.exe                                  — графічний режим (GUI)");
            Console.WriteLine("  Nioh_UK_Installer.exe --install \"<шлях_до_Nioh>\"       — встановити з CLI");
            Console.WriteLine("  Nioh_UK_Installer.exe --restore \"<шлях_до_Nioh>\"       — відновити оригінал");
            Console.WriteLine("  Nioh_UK_Installer.exe --status  \"<шлях_до_Nioh>\"       — перевірити стан");
            Console.WriteLine("  Nioh_UK_Installer.exe /S /D=\"<шлях_до_Nioh>\"           — тихе встановлення (для лаунчерів)");
        }
    }
}
