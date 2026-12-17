import 'package:flutter/material.dart';

import 'package:aveli/shared/navigation/main_menu_destination.dart';
import 'package:aveli/shared/theme/design_tokens.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/glass_card.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';
import 'package:aveli/shared/widgets/semantic_text.dart';

class QualityAssurancePage extends StatelessWidget {
  const QualityAssurancePage({super.key});

  static const List<(String, String)> _components = [
    (
      'Kunskap och förståelse',
      'Du visar att du har förstått utbildningens innehåll, metoder och '
          'grundläggande principer.',
    ),
    (
      'Praktisk tillämpning',
      'Genom övningar och praktiska moment får du visa hur du använder dina '
          'kunskaper i mötet med andra.',
    ),
    (
      'Etik och ansvar',
      'Du lär dig att bemöta klienter med respekt, integritet och förståelse '
          'för personliga gränser.',
    ),
    (
      'Kommunikation och bemötande',
      'Du utvecklar förmågan att skapa trygghet, lyssna och förmedla dina '
          'kunskaper på ett tydligt och professionellt sätt.',
    ),
    (
      'Personlig utveckling',
      'Du får möjlighet att reflektera över dina styrkor, utvecklingsområden '
          'och ditt ansvar i den yrkesroll du utbildar dig till.',
    ),
    (
      'Återkoppling och bedömning',
      'Genom feedback och utvärdering får du stöd i din utveckling och '
          'möjlighet att visa att du uppnått utbildningens mål.',
    ),
  ];

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final textStyle = theme.textTheme.bodyLarge?.copyWith(
      color: DesignTokens.bodyTextColor,
      height: 1.5,
    );
    final subheadingStyle = theme.textTheme.titleMedium?.copyWith(
      color: DesignTokens.bodyTextColor,
    );

    Widget subheading(String text) => Semantics(
      header: true,
      child: SectionHeading(
        text,
        baseStyle: subheadingStyle,
        fontWeight: FontWeight.w700,
        maxLines: 3,
      ),
    );

    return AppScaffold(
      title: MainMenuDestination.quality.label,
      showHomeAction: false,
      useBasePage: false,
      maxContentWidth: 700,
      body: ListView(
        children: [
          GlassCard(
            opacity: 0.92,
            padding: const EdgeInsets.all(24),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Semantics(
                  header: true,
                  child: SectionHeading(
                    'Kvalitetssäkring – din väg till en professionell '
                    'AVELI-representant',
                    baseStyle: theme.textTheme.headlineSmall?.copyWith(
                      color: DesignTokens.bodyTextColor,
                    ),
                    maxLines: 4,
                  ),
                ),
                const SizedBox(height: 16),
                Text(
                  'Alla elever som utbildar sig hos AVELI genomgår en '
                  'kvalitetssäkring som är en viktig del av utbildningen. '
                  'Syftet är att säkerställa att du inte bara har '
                  'tillgodogjort dig utbildningens kunskaper, utan också kan '
                  'omsätta dem i praktiken på ett tryggt, etiskt och '
                  'professionellt sätt.',
                  style: textStyle,
                ),
                const SizedBox(height: 24),
                subheading('Vad innebär kvalitetssäkringen?'),
                const SizedBox(height: 12),
                Text(
                  'Kvalitetssäkringen omfattar flera viktiga delar:',
                  style: textStyle,
                ),
                const SizedBox(height: 8),
                for (final (label, body) in _components)
                  Padding(
                    padding: const EdgeInsets.only(top: 8),
                    child: Text.rich(
                      TextSpan(
                        children: [
                          TextSpan(
                            text: '$label: ',
                            style: const TextStyle(fontWeight: FontWeight.w700),
                          ),
                          TextSpan(text: body),
                        ],
                      ),
                      style: textStyle,
                    ),
                  ),
                const SizedBox(height: 24),
                subheading(
                  'Vad betyder det att vara en kvalitetssäkrad '
                  'AVELI-representant?',
                ),
                const SizedBox(height: 12),
                Text(
                  'Det innebär att du har genomgått utbildningens '
                  'kvalitetssäkrande moment och visat att du har de '
                  'kunskaper, praktiska färdigheter och det professionella '
                  'förhållningssätt som AVELI eftersträvar.',
                  style: textStyle,
                ),
                const SizedBox(height: 16),
                Text(
                  'Du representerar inte bara din egen kompetens, utan också '
                  'AVELI värderingar om kunskap, omtanke, etik och personlig '
                  'utveckling.',
                  style: textStyle,
                ),
                const SizedBox(height: 16),
                Text(
                  'Vår ambition är att varje elev ska lämna sin utbildning med '
                  'trygghet i sin kompetens, respekt för sitt ansvar och '
                  'stolthet över att vara en professionell '
                  'AVELI-representant.',
                  style: textStyle,
                ),
                const SizedBox(height: 20),
                GradientButton(
                  onPressed: () => MainMenuDestination.contact.open(context),
                  child: const Text('Kontakta Aveli'),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
