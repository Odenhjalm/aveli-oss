// ignore_for_file: avoid_web_libraries_in_flutter, deprecated_member_use

import 'dart:async';
import 'dart:html';
import 'dart:typed_data';

class PresenceAssetImageFile {
  PresenceAssetImageFile(this.file);

  final File file;

  String get name => file.name;
  int get size => file.size;
  String? get mimeType => file.type.isEmpty ? null : file.type;

  Future<Uint8List> readAsBytes() async {
    final reader = FileReader();
    final completer = Completer<Uint8List>();

    reader.onLoad.listen((_) {
      final result = reader.result;
      if (result is ByteBuffer) {
        completer.complete(Uint8List.view(result));
        return;
      }
      if (result is Uint8List) {
        completer.complete(result);
        return;
      }
      completer.completeError(StateError('Unsupported presence image buffer'));
    });
    reader.onError.listen((_) {
      completer.completeError(StateError('Failed to read presence image'));
    });
    reader.readAsArrayBuffer(file);

    return completer.future;
  }
}

Future<PresenceAssetImageFile?> pickPresenceAssetImageFile() async {
  final input = FileUploadInputElement()
    ..accept = '.jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp'
    ..multiple = false;

  final completer = Completer<PresenceAssetImageFile?>();

  input.onChange.first.then((_) {
    final files = input.files;
    if (files == null || files.isEmpty) {
      completer.complete(null);
      input.remove();
      return;
    }
    completer.complete(PresenceAssetImageFile(files.first));
    input.remove();
  });

  document.body?.append(input);
  input
    ..style.display = 'none'
    ..value = ''
    ..click();

  return completer.future.timeout(
    const Duration(minutes: 5),
    onTimeout: () => null,
  );
}
