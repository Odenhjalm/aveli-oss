import 'dart:io';

import 'package:aveli/core/localization/canonical_runtime_locale.dart';
import 'package:aveli/l10n/app_localizations.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('canonical runtime locale authority', () {
    test('browser or device English resolves to Swedish', () {
      final locale = resolveCanonicalRuntimeLocale(
        const <Locale>[Locale('en', 'US')],
        const <Locale>[Locale('en'), Locale('sv')],
      );

      expect(locale, kCanonicalRuntimeLocale);
      expect(locale.languageCode, 'sv');
      expect(locale.countryCode, 'SE');
    });

    test('unsupported locales resolve to Swedish', () {
      final locale = resolveCanonicalRuntimeLocale(
        const <Locale>[Locale('fr', 'FR'), Locale('de', 'DE')],
        const <Locale>[Locale('en'), Locale('sv')],
      );

      expect(locale, kCanonicalRuntimeLocale);
    });

    test('generated localization runtime supports only Swedish', () {
      expect(
        AppLocalizations.supportedLocales,
        kCanonicalRuntimeSupportedLocales,
      );
      expect(AppLocalizations.delegate.isSupported(const Locale('sv')), isTrue);
      expect(
        AppLocalizations.delegate.isSupported(const Locale('sv', 'SE')),
        isTrue,
      );
      expect(
        AppLocalizations.delegate.isSupported(const Locale('en')),
        isFalse,
      );
      expect(
        AppLocalizations.delegate.isSupported(const Locale('en', 'US')),
        isFalse,
      );
    });

    test('app shell has no English locale fallback authority', () {
      final mainSource = File('lib/main.dart').readAsStringSync();
      expect(mainSource, contains('resolveCanonicalRuntimeLocale'));
      expect(mainSource, isNot(contains("Locale('en')")));
      expect(mainSource, isNot(contains('AppLocalizations.supportedLocales')));

      final generatedSource = File(
        'lib/l10n/app_localizations.dart',
      ).readAsStringSync();
      expect(generatedSource, isNot(contains("Locale('en')")));
      expect(generatedSource, isNot(contains('AppLocalizationsEn')));
    });
  });
}
