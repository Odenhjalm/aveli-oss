import 'dart:io';

import 'package:aveli/config/beta_flags.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('web purchase flag handling', () {
    test('the flag utility requires and exports the purchase flag', () {
      final source = _readFrontend('tool/web_flags.sh');

      expect(
        source,
        contains(
          ': "\${FLUTTER_AVELI_PURCHASES_ENABLED:?Missing FLUTTER_AVELI_PURCHASES_ENABLED}"',
        ),
      );
      expect(
        source,
        contains(
          'export AVELI_PURCHASES_ENABLED="\$FLUTTER_AVELI_PURCHASES_ENABLED"',
        ),
      );
    });

    test('the sample routing profile enables the compiled purchase flag', () {
      final source = _readRepo('frontend/test/fixtures/web_contract/routing.toml');

      expect(source, contains('FLUTTER_AVELI_PURCHASES_ENABLED = "true"'));
    });

    test('the sample step supplies the explicit purchase flag', () {
      final source = _readRepo('frontend/test/fixtures/web_contract/flags.yml');

      expect(source, contains('FLUTTER_AVELI_PURCHASES_ENABLED: "true"'));
      expect(source, contains('bash frontend/tool/web_flags.sh'));
    });

    test(
      'the flag utility forwards subscription and purchase dart-defines',
      () {
        final source = _readFrontend('tool/web_flags.sh');

        expect(
          source,
          contains(
            '--dart-define=SUBSCRIPTIONS_ENABLED="\$SUBSCRIPTIONS_ENABLED"',
          ),
        );
        expect(
          source,
          contains(
            '--dart-define=AVELI_PURCHASES_ENABLED="\$AVELI_PURCHASES_ENABLED"',
          ),
        );
      },
    );

    test('the flag utility forwards the live classroom runtime flag', () {
      final source = _readFrontend('tool/web_flags.sh');

      expect(
        source,
        contains(
          '--dart-define=AVELI_LIVE_CLASSROOM_RUNTIME_ENABLED="\$AVELI_LIVE_CLASSROOM_RUNTIME_ENABLED"',
        ),
      );
    });

    test('the flag utility requires and exports the live classroom runtime flag', () {
      final source = _readFrontend('tool/web_flags.sh');

      expect(
        source,
        contains(
          ': "\${FLUTTER_AVELI_LIVE_CLASSROOM_RUNTIME_ENABLED:?Missing FLUTTER_AVELI_LIVE_CLASSROOM_RUNTIME_ENABLED}"',
        ),
      );
      expect(
        source,
        contains(
          'export AVELI_LIVE_CLASSROOM_RUNTIME_ENABLED="\$FLUTTER_AVELI_LIVE_CLASSROOM_RUNTIME_ENABLED"',
        ),
      );
    });

    test('the sample configuration activates the live classroom runtime flag', () {
      final netlifySource = _readRepo('frontend/test/fixtures/web_contract/routing.toml');
      final deployGuardSource = _readRepo('frontend/test/fixtures/web_contract/flags.yml');

      expect(
        netlifySource,
        contains('FLUTTER_AVELI_LIVE_CLASSROOM_RUNTIME_ENABLED = "true"'),
      );
      expect(
        deployGuardSource,
        contains('FLUTTER_AVELI_LIVE_CLASSROOM_RUNTIME_ENABLED: "true"'),
      );
    });

    test('app bootstrap keeps subscription and purchase flags separate', () {
      final source = _readFrontend('lib/main.dart');

      expect(
        source,
        contains(
          'final subscriptionsEnabled = EnvResolver.subscriptionsEnabled;',
        ),
      );
      expect(
        source,
        isNot(
          contains(
            'EnvResolver.subscriptionsEnabled && betaFlags.allowPurchases',
          ),
        ),
      );
    });

    test('checkout CTA remains gated by runtime readiness and purchases', () {
      final source = _readFrontend(
        'lib/features/payments/presentation/subscribe_screen.dart',
      );

      expect(
        source,
        matches(
          RegExp(
            r'final membershipCheckoutPlatformSupportProvider = Provider<bool>\(\s*'
            r'\(ref\) => supportsEmbeddedMembershipCheckout,\s*'
            r'\);',
            multiLine: true,
          ),
        ),
      );
      expect(
        source,
        contains('ref.watch(membershipCheckoutPlatformSupportProvider)'),
      );
      expect(
        source,
        matches(
          RegExp(
            r'final checkoutBlocked =\s*'
            r'envBlocked \|\|\s*'
            r'stripeKeyMissing \|\|\s*'
            r'!platformSupported \|\|\s*'
            r'!purchasesEnabled;',
            multiLine: true,
          ),
        ),
      );
      expect(
        source,
        contains('if (!ref.read(membershipCheckoutPlatformSupportProvider))'),
      );
      expect(
        source,
        contains('enabled: !checkoutBlocked && submittingInterval == null'),
      );
      expect(source, contains('if (!subscriptionsEnabled)'));
      expect(source, contains('if (!purchasesEnabled)'));
    });

    test(
      'checkout enables only when subscription and purchase flags are true',
      () {
        expect(
          _config(
            subscriptionsEnabled: false,
            purchasesEnabled: true,
          ).purchasesEnabled,
          isFalse,
        );
        expect(
          _config(
            subscriptionsEnabled: true,
            purchasesEnabled: false,
          ).purchasesEnabled,
          isFalse,
        );
        expect(
          _config(
            subscriptionsEnabled: true,
            purchasesEnabled: true,
          ).purchasesEnabled,
          isTrue,
        );
        expect(
          _config(
            subscriptionsEnabled: true,
            purchasesEnabled: true,
            buildChannel: AveliBetaFlags.testFlightBetaChannel,
            iosBeta: true,
          ).purchasesEnabled,
          isFalse,
        );
        expect(
          _config(
            subscriptionsEnabled: true,
            purchasesEnabled: true,
            buildChannel: AveliBetaFlags.internalValidationChannel,
            iosBeta: true,
          ).purchasesEnabled,
          isFalse,
        );
      },
    );
  });
}

AppConfig _config({
  required bool subscriptionsEnabled,
  required bool purchasesEnabled,
  String buildChannel = '',
  bool iosBeta = false,
}) {
  return AppConfig(
    apiBaseUrl: 'https://example.com',
    subscriptionsEnabled: subscriptionsEnabled,
    betaFlags: AveliBetaFlags(
      buildChannel: buildChannel,
      iosBeta: iosBeta,
      purchasesEnabled: purchasesEnabled,
      premiumContentEnabled: false,
      teacherToolsEnabled: false,
      adminToolsEnabled: false,
    ),
  );
}

String _readFrontend(String path) => _read(_frontendRoot.resolve(path));

String _readRepo(String path) => _read(_repoRoot.resolve(path));

String _read(Uri uri) => File.fromUri(uri).readAsStringSync();

Uri get _frontendRoot => _repoRoot.resolve('frontend/');

Uri get _repoRoot {
  final current = Directory.current.absolute;
  if (_basename(current.path) == 'frontend') {
    return current.parent.uri;
  }
  return current.uri;
}

String _basename(String path) {
  return path
      .split(RegExp(r'[\\/]'))
      .where((segment) => segment.isNotEmpty)
      .last;
}
