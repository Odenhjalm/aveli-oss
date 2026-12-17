import 'dart:io';

import 'package:aveli/l10n/app_localizations.dart';
import 'package:aveli/l10n/app_localizations_sv.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('app shell Swedish l10n authority', () {
    test(
      'selected shell copy resolves from generated Swedish localizations',
      () {
        final l10n = AppLocalizationsSv();

        expect(AppLocalizations.supportedLocales, const [Locale('sv', 'SE')]);
        expect(l10n.commonLogin, 'Logga in');
        expect(l10n.commonCreateAccount, 'Skapa konto');
        expect(l10n.commonEmailAddress, 'E-postadress');
        expect(l10n.authForgotPasswordTitle, 'Glömt lösenord');
        expect(l10n.settingsTitle, 'Inställningar');
        expect(l10n.navHomeTooltip, 'Hem');
        expect(l10n.navCourseCatalogTooltip, 'Alla kurser');
        expect(l10n.navAveliJourneyTooltip, 'Aveli Journey');
        expect(l10n.onboardingProfileTitle, 'Skapa profil');
      },
    );

    test('scoped shell files do not own migrated shell literals', () {
      final scopedFiles = <String>[
        'lib/features/auth/presentation/login_page.dart',
        'lib/features/auth/presentation/signup_page.dart',
        'lib/features/auth/presentation/forgot_password_page.dart',
        'lib/features/auth/presentation/new_password_page.dart',
        'lib/features/auth/presentation/verify_email_page.dart',
        'lib/features/auth/presentation/settings_page.dart',
        'lib/features/onboarding/onboarding_profile_page.dart',
        'lib/shared/widgets/app_scaffold.dart',
        'lib/shared/widgets/top_nav_action_buttons.dart',
      ];
      final forbiddenShellLiterals = <String>[
        "'Logga in'",
        '"Logga in"',
        "'Skapa konto'",
        '"Skapa konto"',
        "'E-postadress'",
        '"E-postadress"',
        "'Lösenord'",
        '"Lösenord"',
        "'Glömt lösenord'",
        '"Glömt lösenord"',
        "'Skicka återställningsinstruktioner'",
        '"Skicka återställningsinstruktioner"',
        "'Nytt lösenord'",
        '"Nytt lösenord"',
        "'Spara nytt lösenord'",
        '"Spara nytt lösenord"',
        "'Inställningar'",
        '"Inställningar"',
        "'Visa profil'",
        '"Visa profil"',
        "'Logga ut'",
        '"Logga ut"',
        "'Integritetspolicy'",
        '"Integritetspolicy"',
        "'Villkor'",
        '"Villkor"',
        "'Hem'",
        '"Hem"',
        "'Profil'",
        '"Profil"',
        "'Lärarhem'",
        '"Lärarhem"',
        "'Namn'",
        '"Namn"',
        "'Bio'",
        '"Bio"',
        "'Valfritt'",
        '"Valfritt"',
        "'Fortsätt'",
        '"Fortsätt"',
      ];

      for (final path in scopedFiles) {
        final source = File(path).readAsStringSync();
        expect(
          source.contains('l10n') || source.contains('AppChromeNav'),
          isTrue,
          reason:
              '$path should read shell copy from l10n or navigation authority',
        );
        for (final literal in forbiddenShellLiterals) {
          expect(
            source.contains(literal),
            isFalse,
            reason: '$path still owns migrated shell literal $literal',
          );
        }
      }
    });

    test('scoped shell migration does not add English fallback authority', () {
      for (final path in <String>[
        'lib/features/auth/presentation/login_page.dart',
        'lib/features/auth/presentation/signup_page.dart',
        'lib/features/auth/presentation/forgot_password_page.dart',
        'lib/features/auth/presentation/new_password_page.dart',
        'lib/features/auth/presentation/verify_email_page.dart',
        'lib/features/auth/presentation/settings_page.dart',
        'lib/features/onboarding/onboarding_profile_page.dart',
        'lib/shared/widgets/app_scaffold.dart',
        'lib/shared/widgets/top_nav_action_buttons.dart',
      ]) {
        final source = File(path).readAsStringSync();
        expect(source, isNot(contains("?? 'OK'")), reason: path);
        expect(source, isNot(contains('?? "OK"')), reason: path);
        expect(source, isNot(contains('Untitled course')), reason: path);
        expect(source, isNot(contains('Unnamed')), reason: path);
        expect(source, isNot(contains("?? 'unknown'")), reason: path);
        expect(source, isNot(contains('?? "unknown"')), reason: path);
      }
    });
  });
}
