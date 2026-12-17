import 'package:aveli/config/beta_flags.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('iOS beta lifecycle route policy', () {
    test('local simulator stays outside beta lockdown', () {
      const flags = AveliBetaFlags(
        buildChannel: 'local',
        iosBeta: false,
        purchasesEnabled: true,
        premiumContentEnabled: false,
        teacherToolsEnabled: false,
        adminToolsEnabled: false,
      );

      expect(flags.isIosBetaRuntime, isFalse);
      expect(flags.blocksPrivilegedPath('/profile/subscription'), isFalse);
      expect(flags.blocksPrivilegedPath('/checkout/membership'), isFalse);
      expect(flags.apiHeaders, isEmpty);
    });

    test('external TestFlight keeps StoreKit checkout fail-closed', () {
      const flags = AveliBetaFlags(
        buildChannel: AveliBetaFlags.testFlightBetaChannel,
        iosBeta: true,
        purchasesEnabled: true,
        premiumContentEnabled: false,
        teacherToolsEnabled: false,
        adminToolsEnabled: false,
        betaApiBaseUrl: 'https://studio.example.invalid',
      );

      expect(flags.isExternalTestFlightBeta, isTrue);
      expect(flags.isInternalIosValidation, isFalse);
      expect(flags.isTestFlightBeta, isTrue);
      expect(flags.allowPurchases, isFalse);
      expect(flags.blocksPrivilegedPath('/profile/subscription'), isFalse);
      expect(
        flags.blocksPrivilegedPath('/account/deletion/preflight'),
        isFalse,
      );
      expect(flags.blocksPrivilegedPath('/checkout/membership'), isTrue);
      expect(flags.blocksPrivilegedPath('/subscribe'), isTrue);
      expect(
        flags.apiHeaders[AveliBetaFlags.buildChannelHeader],
        AveliBetaFlags.testFlightBetaChannel,
      );
    });

    test('internal iOS validation is distinct and StoreKit fail-closed', () {
      const flags = AveliBetaFlags(
        buildChannel: AveliBetaFlags.internalValidationChannel,
        iosBeta: true,
        purchasesEnabled: true,
        premiumContentEnabled: false,
        teacherToolsEnabled: false,
        adminToolsEnabled: false,
        betaApiBaseUrl: 'https://studio.example.invalid',
      );

      expect(flags.isIosBetaRuntime, isTrue);
      expect(flags.isExternalTestFlightBeta, isFalse);
      expect(flags.isInternalIosValidation, isTrue);
      expect(flags.isTestFlightBeta, isFalse);
      expect(flags.allowPurchases, isFalse);
      expect(flags.blocksPrivilegedPath('/profile/subscription'), isFalse);
      expect(flags.blocksPrivilegedPath('/checkout/membership'), isTrue);
      expect(
        flags.apiHeaders[AveliBetaFlags.buildChannelHeader],
        AveliBetaFlags.internalValidationChannel,
      );
    });
  });
}
