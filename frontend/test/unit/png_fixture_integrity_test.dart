import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';


const _pngMagic =
    'iVBOR'
    'w0KGgo';

int _crc32(List<int> bytes) {
  var crc = 0xFFFFFFFF;
  for (final byte in bytes) {
    crc ^= byte;
    for (var bit = 0; bit < 8; bit++) {
      crc = (crc & 1) != 0 ? (crc >> 1) ^ 0xEDB88320 : crc >> 1;
    }
  }
  return crc ^ 0xFFFFFFFF;
}

int _uint32(Uint8List bytes, int offset) =>
    ByteData.sublistView(bytes, offset, offset + 4).getUint32(0);

String? _pngDefect(Uint8List png) {
  const signature = [0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A];
  if (png.length < 8 ||
      !List.generate(8, (i) => png[i] == signature[i]).every((ok) => ok)) {
    return 'signature';
  }
  var offset = 8;
  Uint8List? header;
  final imageData = BytesBuilder();
  var ended = false;
  while (offset + 12 <= png.length) {
    final length = _uint32(png, offset);
    if (offset + 12 + length > png.length) return 'truncated chunk';
    final typeAndData = png.sublist(offset + 4, offset + 8 + length);
    final type = ascii.decode(typeAndData.sublist(0, 4));
    if (_crc32(typeAndData) != _uint32(png, offset + 8 + length)) {
      return '$type CRC';
    }
    final data = typeAndData.sublist(4);
    if (type == 'IHDR') header = data;
    if (type == 'IDAT') imageData.add(data);
    offset += 12 + length;
    if (type == 'IEND') {
      ended = true;
      break;
    }
  }
  if (header == null || header.length != 13) return 'IHDR';
  if (!ended) return 'IEND';
  final List<int> pixels;
  try {
    pixels = ZLibCodec().decode(imageData.takeBytes());
  } on FormatException {
    return 'IDAT zlib stream';
  }
  final width = _uint32(header, 0);
  final height = _uint32(header, 4);
  final bitDepth = header[8];
  final channels = const {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[header[9]];
  if (channels == null) return 'colour type';
  if (header[12] == 0) {
    final rowBytes = (width * channels * bitDepth + 7) ~/ 8;
    if (pixels.length != height * (1 + rowBytes)) return 'scanline length';
  }
  return null;
}

void main() {
  test('every inline PNG fixture under test/ decodes', () {
    final literal = RegExp('[\'"]($_pngMagic[A-Za-z0-9+/=]+)[\'"]');
    final defects = <String>[];
    var fixtures = 0;
    final sources = Directory('test')
        .listSync(recursive: true)
        .whereType<File>()
        .where((file) => file.path.endsWith('.dart'));
    for (final source in sources) {
      for (final match in literal.allMatches(source.readAsStringSync())) {
        fixtures += 1;
        final defect = _pngDefect(base64Decode(match.group(1)!));
        if (defect != null) defects.add('${source.path}: $defect');
      }
    }

    expect(fixtures, greaterThan(0), reason: 'the scan found no fixtures');
    expect(defects, isEmpty);
  });

  test('the check rejects the corrupt fixture it was written for', () {
    final corrupt = base64Decode(
      '${_pngMagic}AAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAFgwJ/l5xL2wAAAABJRU5ErkJggg==',
    );
    final valid = base64Decode(
      '${_pngMagic}AAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR42mNgAAIAAAUAAen63NgAAAAASUVORK5CYII=',
    );

    expect(_pngDefect(corrupt), 'IDAT CRC');
    expect(_pngDefect(valid), isNull);
  });
}
