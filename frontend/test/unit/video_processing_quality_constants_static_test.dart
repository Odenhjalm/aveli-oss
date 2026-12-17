import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

void main() {
  test('bridge quality fallbacks match the provider-owned Dart values', () {
    final providerSource = File(
      'lib/shared/media/processing/livekit_video_processing_mode_controller.dart',
    ).readAsStringSync();
    final bridgeSource = File(
      'web/aveli_livekit_background_blur.js',
    ).readAsStringSync();
    final blurSource = File(
      'lib/shared/media/processing/background_blur_processor.dart',
    ).readAsStringSync();
    final imageSource = File(
      'lib/shared/media/processing/background_image_replacement_processor.dart',
    ).readAsStringSync();

    int declarationValue(String source, String pattern) {
      final matches = RegExp(pattern).allMatches(source).toList();
      expect(matches, hasLength(1), reason: 'One declaration for $pattern');
      return int.parse(matches.single.group(1)!);
    }

    final blurRadius = declarationValue(
      providerSource,
      r'const teacherPresenceBlurRadius = (\d+);',
    );
    final maxFramesPerSecond = declarationValue(
      providerSource,
      r'const teacherPresenceMaxFramesPerSecond = (\d+);',
    );

    expect(
      declarationValue(bridgeSource, r'var DEFAULT_BLUR_RADIUS = (\d+);'),
      blurRadius,
    );
    expect(
      declarationValue(
        bridgeSource,
        r'var DEFAULT_MAX_FRAMES_PER_SECOND = (\d+);',
      ),
      maxFramesPerSecond,
    );
    expect(blurSource, contains('required this.blurRadius'));
    expect(blurSource, contains('required this.maxFramesPerSecond'));
    expect(imageSource, contains('required this.maxFramesPerSecond'));
    for (final source in [blurSource, imageSource]) {
      expect(source, isNot(matches(r'this\.blurRadius\s*=')));
      expect(source, isNot(matches(r'this\.maxFramesPerSecond\s*=')));
    }
  });
}
