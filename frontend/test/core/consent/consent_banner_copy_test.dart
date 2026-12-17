import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/consent/consent_banner_copy.dart';
import 'package:aveli/core/consent/consent_service.dart';

void main() {
  test('version 4 asks for the hashed e-mail address and account id', () {
    expect(ConsentService.consentVersion, 4);
    expect(
      consentBannerTitle,
      'Får Aveli mäta och förbättra annonser med Meta?',
    );
    expect(
      consentBannerBody,
      'Om du godkänner använder vi Metas pixel och cookies för att mäta besök, '
      'registreringar och köp och förbättra vilka personer våra annonser visas för. '
      'Vi delar IP-adress, webbläsaruppgifter och cookie-id:n med Meta. Vid '
      'registrering och köp delar vi också din e-postadress och ditt konto-id i '
      'hashad form, så att Meta kan matcha uppgifterna mot ditt Meta-konto. '
      'Samtycket kan även omfatta en registrering du nyss gjort i samma flik. Vi '
      'sparar kopplingen mellan annonsen och ditt konto i högst 30 dagar. Du kan '
      'använda Aveli även om du avvisar och ändra ditt val i profilen eller under '
      'Cookieinställningar längst ned på startsidan.',
    );
  });

  test('version 4 names every fact the consent covers', () {
    for (final phrase in <String>[
      'Metas pixel och cookies',
      'en registrering du nyss gjort i samma flik',
      'IP-adress',
      'webbläsaruppgifter',
      'din e-postadress och ditt konto-id i hashad form',
      'förbättra vilka personer våra annonser visas för',
      'Du kan använda Aveli även om du avvisar',
      'högst 30 dagar',
      'i profilen',
      'Cookieinställningar längst ned på startsidan',
    ]) {
      expect(consentBannerBody, contains(phrase), reason: phrase);
    }
    expect(consentBannerBody, isNot(contains('krypter')));
  });
}
