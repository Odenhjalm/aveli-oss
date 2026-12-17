import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/media/application/profile_avatar_upload_controller.dart';

void main() {
  group('profile avatar picker contract', () {
    test('passes valid iOS UTIs with the supported avatar extensions', () {
      expect(profileAvatarAcceptedTypeGroup.extensions, [
        'jpg',
        'jpeg',
        'png',
        'webp',
      ]);
      expect(profileAvatarAcceptedTypeGroup.uniformTypeIdentifiers, isNotNull);
      expect(profileAvatarAcceptedTypeGroup.uniformTypeIdentifiers, [
        'public.jpeg',
        'public.png',
        'org.webmproject.webp',
      ]);
      expect(profileAvatarAcceptedTypeGroup.allowsAny, isFalse);
    });

    test('preserves avatar MIME type support by filename', () {
      expect(profileAvatarMimeTypeFromFilename('avatar.jpg'), 'image/jpeg');
      expect(profileAvatarMimeTypeFromFilename('avatar.jpeg'), 'image/jpeg');
      expect(profileAvatarMimeTypeFromFilename('avatar.png'), 'image/png');
      expect(profileAvatarMimeTypeFromFilename('avatar.webp'), 'image/webp');
      expect(profileAvatarMimeTypeFromFilename('avatar.gif'), isNull);
    });

    test('detects iOS photo-library images from bytes before filename', () {
      expect(
        profileAvatarMimeTypeFromSelection(
          filename: 'IMG_0001.HEIC',
          bytes: Uint8List.fromList(<int>[0xFF, 0xD8, 0xFF, 0xE0]),
        ),
        'image/jpeg',
      );
      expect(
        profileAvatarMimeTypeFromSelection(
          filename: 'IMG_0002',
          bytes: Uint8List.fromList(<int>[
            0x89,
            0x50,
            0x4E,
            0x47,
            0x0D,
            0x0A,
            0x1A,
            0x0A,
          ]),
        ),
        'image/png',
      );
      expect(
        profileAvatarMimeTypeFromSelection(
          filename: 'IMG_0003',
          bytes: Uint8List.fromList(<int>[
            0x52,
            0x49,
            0x46,
            0x46,
            0x00,
            0x00,
            0x00,
            0x00,
            0x57,
            0x45,
            0x42,
            0x50,
          ]),
        ),
        'image/webp',
      );
    });

    test('falls back to picker extension when filename has no extension', () {
      expect(
        profileAvatarMimeTypeFromSelection(
          filename: 'IMG_0004',
          extension: 'JPG',
          bytes: Uint8List.fromList(<int>[0x00, 0x01]),
        ),
        'image/jpeg',
      );
      expect(
        profileAvatarMimeTypeFromSelection(
          filename: '',
          extension: '.png',
          bytes: Uint8List.fromList(<int>[0x00, 0x01]),
        ),
        'image/png',
      );
    });

    test('rejects unsupported iOS image representations before upload', () {
      expect(
        profileAvatarMimeTypeFromSelection(
          filename: 'IMG_0005.HEIC',
          extension: 'heic',
          bytes: Uint8List.fromList(<int>[0x00, 0x01]),
        ),
        isNull,
      );
    });
  });
}
