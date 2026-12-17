import 'dart:typed_data';

import 'package:file_selector/file_selector.dart' as fs;

class PresenceAssetImageFile {
  PresenceAssetImageFile(this.file, this.mimeType, this.size);

  final fs.XFile file;
  final String? mimeType;
  final int size;

  String get name => file.name;

  Future<Uint8List> readAsBytes() => file.readAsBytes();
}

Future<PresenceAssetImageFile?> pickPresenceAssetImageFile() async {
  final typeGroup = fs.XTypeGroup(
    label: 'presence-image',
    extensions: const ['jpg', 'jpeg', 'png', 'webp'],
  );
  final file = await fs.openFile(acceptedTypeGroups: [typeGroup]);
  if (file == null) return null;
  final size = await file.length();
  return PresenceAssetImageFile(file, _guessMimeType(file.name), size);
}

String? _guessMimeType(String name) {
  final lower = name.toLowerCase();
  if (lower.endsWith('.jpg') || lower.endsWith('.jpeg')) {
    return 'image/jpeg';
  }
  if (lower.endsWith('.png')) {
    return 'image/png';
  }
  if (lower.endsWith('.webp')) {
    return 'image/webp';
  }
  return null;
}
