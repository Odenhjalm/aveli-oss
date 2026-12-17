import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:intl/intl.dart' as intl;

import 'app_localizations_sv.dart';

// ignore_for_file: type=lint

abstract class AppLocalizations {
  AppLocalizations(String locale)
    : localeName = intl.Intl.canonicalizedLocale(locale.toString());

  final String localeName;

  static AppLocalizations? of(BuildContext context) {
    return Localizations.of<AppLocalizations>(context, AppLocalizations);
  }

  static const LocalizationsDelegate<AppLocalizations> delegate =
      _AppLocalizationsDelegate();

  static const List<LocalizationsDelegate<dynamic>> localizationsDelegates =
      <LocalizationsDelegate<dynamic>>[
        delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
      ];

  static const List<Locale> supportedLocales = <Locale>[Locale('sv', 'SE')];

  String get appTitle;

  String get navHomeTooltip;

  String get navCourseCatalogTooltip;

  String get navAveliJourneyTooltip;

  String get navTeacherHomeTooltip;

  String get navStudioTooltip;

  String get navMediaControlTooltip;

  String get navProfileTooltip;

  String get commonBack;

  String get commonLogin;

  String get commonLogout;

  String get commonCreateAccount;

  String get commonEmailAddress;

  String get commonEmailHint;

  String get commonPassword;

  String get commonPasswordHint;

  String get commonOptional;

  String get authEmailRequired;

  String get authEmailInvalid;

  String get authPasswordMinLength;

  String authLoginDisabledMessage(String envMessage);

  String authLoginSuccess(String email);

  String get authLoginFailureGeneric;

  String get authForgotPasswordAction;

  String get authSignupPrompt;

  String authSignupDisabledMessage(String envMessage);

  String get authSignupSuccessMessage;

  String get authAlternativesTitle;

  String get authMagicLinksUnavailableSnack;

  String get authMagicLinkUnavailableButton;

  String get authGenericFailure;

  String get authForgotPasswordTitle;

  String get authForgotPasswordHeading;

  String get authForgotPasswordInstructions;

  String authForgotPasswordDisabledMessage(String envMessage);

  String get authForgotPasswordSubmit;

  String get authBackToLogin;

  String authResetInstructionsSent(String email);

  String get authNewPasswordTitle;

  String get authInvalidResetLinkTitle;

  String get authInvalidResetLinkBody;

  String get authRequestNewLink;

  String authPasswordChangeDisabledMessage(String envMessage);

  String get authSetNewPasswordHeading;

  String get authNewPasswordInstructions;

  String get authNewPasswordLabel;

  String get authConfirmNewPasswordLabel;

  String get authSaveNewPassword;

  String get authPasswordUpdatedMessage;

  String get authConfirmPasswordRequired;

  String get authPasswordsDoNotMatch;

  String get authVerifyEmailTitle;

  String get authVerifyEmailLoading;

  String get authVerifyEmailCheckTitle;

  String authVerifyEmailSentTo(String email);

  String get authVerifyEmailGenericInstruction;

  String get authVerifyEmailFailedTitle;

  String get authVerifyEmailFailedBody;

  String get authVerifyEmailUnableGeneric;

  String get authVerifyEmailMissingTarget;

  String get authVerifyEmailSentAgain;

  String get authVerifyEmailSendFailed;

  String get authVerifyEmailSuccessTitle;

  String get authVerifyEmailSuccessLoginBody;

  String get authVerifyEmailSuccessAutoBody;

  String get authGoToLogin;

  String get authResendVerification;

  String get settingsTitle;

  String get settingsAccountTitle;

  String get settingsViewProfile;

  String get settingsLoggedOutSnack;

  String get settingsNotLoggedIn;

  String get settingsPrivacyTitle;

  String get settingsPrivacyPolicy;

  String get settingsTerms;

  String get onboardingProfileTitle;

  String get onboardingProfileHeading;

  String get onboardingProfileBody;

  String get onboardingProfileReferralNote;

  String get onboardingProfileNameLabel;

  String get onboardingProfileNameHint;

  String get onboardingProfileBioLabel;

  String get onboardingProfileContinue;

  String get onboardingProfileAvatarSemantics;

  String get onboardingProfileAvatarSaved;

  String get onboardingProfileAvatarSaveFailed;

  String get onboardingProfileNameRequired;

  String onboardingProfileSaveFailed(String message);
}

class _AppLocalizationsDelegate
    extends LocalizationsDelegate<AppLocalizations> {
  const _AppLocalizationsDelegate();

  @override
  Future<AppLocalizations> load(Locale locale) {
    return SynchronousFuture<AppLocalizations>(lookupAppLocalizations(locale));
  }

  @override
  bool isSupported(Locale locale) =>
      <String>['sv'].contains(locale.languageCode);

  @override
  bool shouldReload(_AppLocalizationsDelegate old) => false;
}

AppLocalizations lookupAppLocalizations(Locale locale) {
  switch (locale.languageCode) {
    case 'sv':
      return AppLocalizationsSv();
  }

  throw FlutterError(
    'AppLocalizations.delegate failed to load unsupported locale "$locale". This is likely '
    'an issue with the localizations generation tool. Please file an issue '
    'on GitHub with a reproducible sample app and the gen-l10n configuration '
    'that was used.',
  );
}
