import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

void main() {
  test(
    'hosted course checkout uses browser redirect instead of checkout route',
    () {
      final coursePage = _readFrontendSource(
        'lib/features/courses/presentation/course_page.dart',
      );
      final paywallPrompt = _readFrontendSource(
        'lib/features/payments/presentation/paywall_prompt.dart',
      );
      final redirectBridge = _readFrontendSource(
        'lib/shared/navigation/hosted_checkout_redirect.dart',
      );
      final redirectWeb = _readFrontendSource(
        'lib/shared/navigation/hosted_checkout_redirect_web.dart',
      );

      expect(
        coursePage,
        contains('await redirectToHostedCheckout(launch.url);'),
      );
      expect(
        paywallPrompt,
        contains('await redirectToHostedCheckout(launch.url);'),
      );
      expect(coursePage, isNot(contains('AppRoute.checkout')));
      expect(paywallPrompt, isNot(contains('AppRoute.checkout')));
      expect(
        redirectBridge,
        contains("if (dart.library.html) 'hosted_checkout_redirect_web.dart'"),
      );
      expect(redirectWeb, contains('html.window.location.href = url'));
    },
  );
}

String _readFrontendSource(String frontendRelativePath) {
  final candidates = [
    File(frontendRelativePath),
    File('frontend/$frontendRelativePath'),
  ];
  for (final file in candidates) {
    if (file.existsSync()) {
      return file.readAsStringSync();
    }
  }
  fail('Source file not found: $frontendRelativePath');
}
