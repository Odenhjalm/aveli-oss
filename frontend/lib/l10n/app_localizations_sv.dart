// ignore: unused_import
import 'package:intl/intl.dart' as intl;
import 'app_localizations.dart';

// ignore_for_file: type=lint

class AppLocalizationsSv extends AppLocalizations {
  AppLocalizationsSv([String locale = 'sv_SE']) : super(locale);

  @override
  String get appTitle => 'Aveli';

  @override
  String get navHomeTooltip => 'Hem';

  @override
  String get navCourseCatalogTooltip => 'Alla kurser';

  @override
  String get navAveliJourneyTooltip => 'Aveli Journey';

  @override
  String get navTeacherHomeTooltip => 'Lärarhem';

  @override
  String get navStudioTooltip => 'Studio';

  @override
  String get navMediaControlTooltip => 'Mediekontroll';

  @override
  String get navProfileTooltip => 'Profil';

  @override
  String get commonBack => 'Tillbaka';

  @override
  String get commonLogin => 'Logga in';

  @override
  String get commonLogout => 'Logga ut';

  @override
  String get commonCreateAccount => 'Skapa konto';

  @override
  String get commonEmailAddress => 'E-postadress';

  @override
  String get commonEmailHint => 'demo-03ab67d@example.invalid';

  @override
  String get commonPassword => 'Lösenord';

  @override
  String get commonPasswordHint => 'Minst 6 tecken';

  @override
  String get commonOptional => 'Valfritt';

  @override
  String get authEmailRequired => 'Ange en e-postadress.';

  @override
  String get authEmailInvalid => 'Ogiltig e-postadress.';

  @override
  String get authPasswordMinLength => 'Lösenordet måste vara minst 6 tecken.';

  @override
  String authLoginDisabledMessage(String envMessage) {
    return '$envMessage Logga in är avstängt tills konfigurationen är klar.';
  }

  @override
  String authLoginSuccess(String email) {
    return 'Inloggad som $email';
  }

  @override
  String get authLoginFailureGeneric => 'Inloggning misslyckades.';

  @override
  String get authForgotPasswordAction => 'Glömt lösenord?';

  @override
  String get authSignupPrompt => 'Har du konto? Logga in';

  @override
  String authSignupDisabledMessage(String envMessage) {
    return '$envMessage Nyregistrering är avstängd tills konfigurationen är klar.';
  }

  @override
  String get authSignupSuccessMessage => 'Kontot är skapat.';

  @override
  String get authAlternativesTitle => 'Alternativ';

  @override
  String get authMagicLinksUnavailableSnack =>
      'Magiska länkar kommer tillbaka när e-postflödet är klart.';

  @override
  String get authMagicLinkUnavailableButton =>
      'Skicka magisk länk (ej tillgängligt)';

  @override
  String get authGenericFailure => 'Något gick fel. Försök igen.';

  @override
  String get authForgotPasswordTitle => 'Glömt lösenord';

  @override
  String get authForgotPasswordHeading => 'Glömt lösenord?';

  @override
  String get authForgotPasswordInstructions =>
      'Ange din e-postadress så skickar vi instruktioner för hur du återställer ditt lösenord.';

  @override
  String authForgotPasswordDisabledMessage(String envMessage) {
    return '$envMessage Återställning av lösenord är avstängd tills konfigurationen är klar.';
  }

  @override
  String get authForgotPasswordSubmit => 'Skicka återställningsinstruktioner';

  @override
  String get authBackToLogin => 'Tillbaka till logga in';

  @override
  String authResetInstructionsSent(String email) {
    return 'Om adressen finns skickar vi nu instruktioner till $email.';
  }

  @override
  String get authNewPasswordTitle => 'Nytt lösenord';

  @override
  String get authInvalidResetLinkTitle => 'Länken är ogiltig';

  @override
  String get authInvalidResetLinkBody =>
      'Återställningslänken saknas eller har gått ut. Be om en ny länk för att fortsätta.';

  @override
  String get authRequestNewLink => 'Be om ny länk';

  @override
  String authPasswordChangeDisabledMessage(String envMessage) {
    return '$envMessage Lösenordsbyte är avstängt tills konfigurationen är klar.';
  }

  @override
  String get authSetNewPasswordHeading => 'Sätt nytt lösenord';

  @override
  String get authNewPasswordInstructions =>
      'Välj ett nytt lösenord för ditt konto.';

  @override
  String get authNewPasswordLabel => 'Nytt lösenord';

  @override
  String get authConfirmNewPasswordLabel => 'Bekräfta nytt lösenord';

  @override
  String get authSaveNewPassword => 'Spara nytt lösenord';

  @override
  String get authPasswordUpdatedMessage =>
      'Lösenord uppdaterat. Du kan nu logga in.';

  @override
  String get authConfirmPasswordRequired => 'Bekräfta ditt nya lösenord.';

  @override
  String get authPasswordsDoNotMatch => 'Lösenorden matchar inte.';

  @override
  String get authVerifyEmailTitle => 'Verifiera e-post';

  @override
  String get authVerifyEmailLoading => 'Verifierar din e-post...';

  @override
  String get authVerifyEmailCheckTitle => 'Verifieringslänk skickad';

  @override
  String authVerifyEmailSentTo(String email) {
    return 'Vi har skickat en verifieringslänk till $email. Kontot kan användas direkt.';
  }

  @override
  String get authVerifyEmailGenericInstruction =>
      'Kontot kan användas direkt. Länken verifierar bara e-postadressen.';

  @override
  String get authVerifyEmailFailedTitle =>
      'Verifieringslänken gick inte att använda';

  @override
  String get authVerifyEmailFailedBody =>
      'Begär ett nytt verifieringsmail och försök igen.';

  @override
  String get authVerifyEmailUnableGeneric =>
      'Kunde inte verifiera e-postadressen.';

  @override
  String get authVerifyEmailMissingTarget =>
      'Kunde inte avgöra vilken e-postadress som ska användas.';

  @override
  String get authVerifyEmailSentAgain => 'En ny verifieringslänk har skickats.';

  @override
  String get authVerifyEmailSendFailed => 'Kunde inte skicka verifieringsmail.';

  @override
  String get authVerifyEmailSuccessTitle => 'E-postadressen är verifierad';

  @override
  String get authVerifyEmailSuccessLoginBody =>
      'Logga in för att fortsätta onboardingflödet.';

  @override
  String get authVerifyEmailSuccessAutoBody =>
      'Vi uppdaterar ditt konto och skickar dig vidare automatiskt.';

  @override
  String get authGoToLogin => 'Till inloggning';

  @override
  String get authResendVerification => 'Skicka ny verifieringslänk';

  @override
  String get settingsTitle => 'Inställningar';

  @override
  String get settingsAccountTitle => 'Konto';

  @override
  String get settingsViewProfile => 'Visa profil';

  @override
  String get settingsLoggedOutSnack => 'Utloggad';

  @override
  String get settingsNotLoggedIn => 'Du är inte inloggad.';

  @override
  String get settingsPrivacyTitle => 'Integritet';

  @override
  String get settingsPrivacyPolicy => 'Integritetspolicy';

  @override
  String get settingsTerms => 'Villkor';

  @override
  String get onboardingProfileTitle => 'Skapa profil';

  @override
  String get onboardingProfileHeading => 'Vad ska vi kalla dig?';

  @override
  String get onboardingProfileBody =>
      'Skriv ditt namn så kan vi välkomna dig rätt. Bio är valfritt och profilbild kan läggas till nu eller senare.';

  @override
  String get onboardingProfileReferralNote =>
      'Din referenskod kopplas när profilen sparas.';

  @override
  String get onboardingProfileNameLabel => 'Namn';

  @override
  String get onboardingProfileNameHint => 'Ditt namn';

  @override
  String get onboardingProfileBioLabel => 'Bio';

  @override
  String get onboardingProfileContinue => 'Fortsätt';

  @override
  String get onboardingProfileAvatarSemantics => 'Välj profilbild';

  @override
  String get onboardingProfileAvatarSaved => 'Profilbilden är sparad.';

  @override
  String get onboardingProfileAvatarSaveFailed =>
      'Kunde inte spara profilbilden. Försök igen.';

  @override
  String get onboardingProfileNameRequired =>
      'Skriv ditt namn för att fortsätta.';

  @override
  String onboardingProfileSaveFailed(String message) {
    return 'Kunde inte spara profilen: $message';
  }
}
