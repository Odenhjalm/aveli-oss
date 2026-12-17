import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

void main() {
  test(
    'Acceptance-compatible frontend source embeds no Production origins',
    () {
      const sourcePaths = <String>[
        'lib/config/beta_flags.dart',
        'lib/core/env/app_config.dart',
        'lib/core/env/env_resolver.dart',
        'lib/features/landing/presentation/landing_page.dart',
        'lib/features/payments/presentation/subscribe_screen.dart',
        'lib/widgets/base_page.dart',
      ];
      const forbiddenOrigins = <String>[
        'https://studio.example.invalid',
        'https://app.example.invalid',
      ];

      for (final sourcePath in sourcePaths) {
        final source = File(sourcePath).readAsStringSync();
        for (final forbiddenOrigin in forbiddenOrigins) {
          expect(
            source,
            isNot(contains(forbiddenOrigin)),
            reason: '$sourcePath must not embed $forbiddenOrigin',
          );
        }
      }
    },
  );
}
