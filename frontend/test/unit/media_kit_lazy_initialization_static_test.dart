import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

void main() {
  group('MediaKit lazy initialization', () {
    test('application startup does not initialize MediaKit', () {
      final main = File('lib/main.dart').readAsStringSync();

      expect(main, isNot(contains("package:media_kit/media_kit.dart")));
      expect(main, isNot(contains('MediaKit.ensureInitialized(')));
      expect(main, contains('runApp('));
    });

    test('only the lazy initialization authority calls MediaKit directly', () {
      final calls = <String>[];
      for (final entity in Directory('lib').listSync(recursive: true)) {
        if (entity is! File || !entity.path.endsWith('.dart')) {
          continue;
        }
        final source = entity.readAsStringSync();
        if (source.contains('MediaKit.ensureInitialized(')) {
          calls.add(entity.path.replaceAll('\\', '/'));
        }
      }

      expect(calls, [
        'lib/shared/media/runtime/media_kit_lazy_initializer.dart',
      ]);
    });

    test('startup and unauthenticated surfaces do not depend on MediaKit', () {
      const startupFiles = [
        'lib/main.dart',
        'lib/core/auth/auth_controller.dart',
        'lib/core/bootstrap/auth_boot_page.dart',
        'lib/core/routing/app_router.dart',
        'lib/features/auth/presentation/login_page.dart',
        'lib/features/auth/presentation/signup_page.dart',
        'lib/features/home/application/ambient_home_audio_runtime_bridge.dart',
        'lib/features/home/application/home_audio_session_controller.dart',
        'lib/shared/media/runtime/ambient_media_runtime_controller.dart',
      ];

      for (final path in startupFiles) {
        final source = File(path).readAsStringSync();
        expect(
          source,
          isNot(contains('package:media_kit')),
          reason: '$path must not import MediaKit on startup',
        );
        expect(
          source,
          isNot(contains('ensureMediaKitInitializedForPlayback')),
          reason: '$path must not initialize MediaKit on startup',
        );
      }
    });

    test(
      'real MediaKit consumers initialize lazily before creating players',
      () {
        final inlineVideo = File(
          'lib/shared/widgets/media_player.dart',
        ).readAsStringSync();
        final lessonPreview = File(
          'lib/shared/widgets/lesson_media_preview.dart',
        ).readAsStringSync();

        expect(
          inlineVideo,
          contains(
            'ensureMediaKitInitializedForPlayback();\n'
            '      if (!mounted) return;\n'
            '      final player = mk.Player();',
          ),
        );
        expect(
          lessonPreview,
          contains(
            'if (_useMediaKit) {\n'
            '      ensureMediaKitInitializedForPlayback();\n'
            '      _player = Player();',
          ),
        );
      },
    );
  });
}
