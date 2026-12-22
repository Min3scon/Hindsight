using System;
using System.IO;
using System.Text;

namespace Hindsight.Data
{
    /// <summary>Version 2 framing, with backward reading of version 1 record bodies.</summary>
    internal static class HistoryCodec
    {
        internal const int MaxPayloadBytes = 4 * 1024 * 1024;
        internal const int MaxFrameBytes = MaxPayloadBytes + 32768;
        internal static readonly byte[] FileHeader = { 72, 78, 68, 83, 2, 0, 0, 0 };
        internal static readonly Encoding Utf8 = new UTF8Encoding(false, true);
        private static readonly uint[] CrcTable = CreateCrcTable();

        internal static byte[] Encode(long sequence, HistoryRecord record)
        {
            using (var stream = new MemoryStream())
            using (var writer = new BinaryWriter(stream, Utf8, true))
            {
                writer.Write(sequence);
                writer.Write(record.Id.ToByteArray());
                writer.Write(record.UtcTicks);
                WriteText(writer, record.SceneId);
                WriteText(writer, record.BranchId);
                WriteText(writer, record.Kind);
                writer.Write(record.PayloadVersion);
                writer.Write(record.PayloadLength);
                writer.Write(record.Payload);
                writer.Write(record.HasAssetManifest ? record.AssetGuids.Count : -1);
                foreach (string guid in record.AssetGuids) writer.Write(Guid.ParseExact(guid, "N").ToByteArray());
                writer.Flush();
                return stream.ToArray();
            }
        }

        internal static HistoryEntry Decode(byte[] bytes)
        {
            try { return DecodeBody(bytes); }
            catch (DecoderFallbackException e) { throw new InvalidDataException("A step's text is damaged.", e); }
        }

        private static HistoryEntry DecodeBody(byte[] bytes)
        {
            using (var stream = new MemoryStream(bytes, false))
            using (var reader = new BinaryReader(stream, Utf8))
            {
                long sequence = reader.ReadInt64();
                if (sequence < 1) throw new InvalidDataException("A step's number is damaged.");
                var id = new Guid(ReadExact(reader, 16));
                long ticks = reader.ReadInt64();
                string scene = ReadText(reader), branch = ReadText(reader), kind = ReadText(reader);
                int version = reader.ReadInt32();
                int length = reader.ReadInt32();
                if (length < 0 || length > MaxPayloadBytes || length > stream.Length - stream.Position)
                    throw new InvalidDataException("A step's data has an impossible size.");
                byte[] payload = ReadExact(reader, length);
                string[] assets = null;
                if (stream.Position < stream.Length)
                {
                    int count = reader.ReadInt32();
                    if (count < -1 || count > 1024 || stream.Length - stream.Position != Math.Max(0, count) * 16L)
                        throw new InvalidDataException("A step's list of assets is damaged.");
                    if (count >= 0)
                    {
                        assets = new string[count];
                        for (int i = 0; i < count; i++) assets[i] = new Guid(ReadExact(reader, 16)).ToString("N");
                    }
                }
                try { return new HistoryEntry(sequence, new HistoryRecord(id, ticks, scene, branch, kind, version, payload, assets, true)); }
                catch (ArgumentException exception) { throw new InvalidDataException("A step's details are damaged.", exception); }
            }
        }

        private static void WriteText(BinaryWriter writer, string text)
        {
            byte[] bytes = Utf8.GetBytes(text);
            writer.Write(bytes.Length);
            writer.Write(bytes);
        }

        private static string ReadText(BinaryReader reader)
        {
            int length = reader.ReadInt32();
            if (length < 1 || length > 4096) throw new InvalidDataException("A step's text has an impossible size.");
            return Utf8.GetString(ReadExact(reader, length));
        }

        internal static byte[] ReadExact(BinaryReader reader, int length)
        {
            byte[] bytes = reader.ReadBytes(length);
            if (bytes.Length != length) throw new EndOfStreamException();
            return bytes;
        }

        internal static uint Checksum(byte[] bytes)
        {
            uint crc = 0xffffffff;
            foreach (byte value in bytes) crc = (crc >> 8) ^ CrcTable[(crc ^ value) & 255];
            return ~crc;
        }

        private static uint[] CreateCrcTable()
        {
            var table = new uint[256];
            for (uint index = 0; index < table.Length; index++)
            {
                uint crc = index;
                for (int bit = 0; bit < 8; bit++) crc = (crc >> 1) ^ ((crc & 1) != 0 ? 0xedb88320u : 0u);
                table[index] = crc;
            }
            return table;
        }
    }
}
