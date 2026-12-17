library;

import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/studio/data/offer_campaign_models.dart';
import 'package:aveli/features/studio/presentation/offer_campaign_panel.dart';

Widget _host(Widget child) => MaterialApp(
  home: Scaffold(body: SingleChildScrollView(child: child)),
);

OfferCampaign _campaign({
  required int total,
  required int suppressed,
  required int reachable,
  int withoutEmail = 0,
  bool previewCurrent = false,
}) {
  final now = DateTime.now();
  return OfferCampaign(
    id: 'campaign-1',
    specialOfferId: 'offer-1',
    startsAt: now,
    endsAt: now.add(const Duration(days: 7)),
    audienceKind: CampaignAudienceKind.allMembers,
    lifecycleStatus: 'draft',
    letter: const CampaignLetterDraft(
      subject: 'Ämne',
      title: 'Titel',
      heading: 'Hej',
      body: 'Text',
      paragraphSecondary: 'Andra',
      ctaLabel: 'Visa',
    ),
    audience: CampaignAudienceSummary(
      total: total,
      suppressedOwnership: suppressed,
      reachable: reachable,
      withoutEmail: withoutEmail,
    ),
    previewCurrent: previewCurrent,
  );
}

void _seedOccurrence(CampaignPanelController controller) {
  final occurrence = CampaignOccurrence(
    id: 'occurrence-1',
    ordinal: 1,
    localDate: DateTime(2026, 9, 6),
    hour: 18,
    minute: 0,
    lifecycleStatus: 'planned',
  );
  controller.applySchedule(
    CampaignSchedule(
      campaignId: controller.campaignId ?? 'campaign-1',
      revision: 1,
      scheduleHash: List<String>.filled(64, 'a').join(),
      items: <CampaignOccurrence>[occurrence],
    ),
  );
  controller.applyOccurrenceLetter(
    const CampaignOccurrenceLetter(
      occurrenceId: 'occurrence-1',
      ordinal: 1,
      letter: CampaignLetterDraft(
        subject: 'Ämne',
        title: '',
        heading: 'Hej',
        body: 'Text',
        paragraphSecondary: 'Andra',
        ctaLabel: 'Visa',
      ),
      revision: 1,
      contentHash: 'b',
      etag: '"etag"',
      provenance: 'manual',
      previewCurrent: false,
    ),
  );
}

void main() {
  test('Generation distinguishes protected emails from failed emails', () {
    CampaignGenerationResult result(List<String> statuses) =>
        CampaignGenerationResult.fromJson({
          'status': 'failed',
          'items': [
            for (final status in statuses) {'status': status},
          ],
        });
    final protected = campaignGenerationMessage(result(['protected']));
    expect(protected, contains('Ditt sparade brev behölls'));
    expect(protected, contains('skicka ett prov'));
    expect(protected, isNot(contains('Försök igen')));
    final mixed = campaignGenerationMessage(
      result(['persisted', 'protected', 'provider_failed']),
    );
    expect(mixed, contains('1 brev sparades'));
    expect(mixed, contains('1 brev kunde inte genereras'));
    expect(
      campaignGenerationMessage(result(['provider_failed'])),
      isNot(contains('behölls')),
    );
  });
  testWidgets('Start confirmation explains locking and automatic delivery', (
    tester,
  ) async {
    late BuildContext context;
    await tester.pumpWidget(
      MaterialApp(
        home: Builder(
          builder: (value) {
            context = value;
            return const Scaffold();
          },
        ),
      ),
    );
    final result = showOccurrenceCampaignStartDialog(
      context,
      currentPreviewCount: 1,
      totalLetterCount: 2,
    );
    await tester.pumpAndSettle();

    expect(find.text('Starta kampanjen?'), findsOneWidget);
    expect(find.textContaining('målgruppen och alla brev'), findsOneWidget);
    expect(find.textContaining('automatiskt varje brev'), findsOneWidget);
    expect(
      find.textContaining(
        '1 av 2 brev har aktuella prov. Det räcker med ett aktuellt prov.',
      ),
      findsOneWidget,
    );
    await tester.tap(find.byKey(const ValueKey('campaign_start_confirm')));
    await tester.pumpAndSettle();
    expect(await result, isTrue);
    final blocked = showOccurrenceCampaignStartDialog(
      context,
      currentPreviewCount: 0,
      totalLetterCount: 2,
    );
    await tester.pumpAndSettle();
    expect(find.textContaining(campaignPreviewRequiredMessage), findsOneWidget);
    expect(
      tester
          .widget<FilledButton>(
            find.byKey(const ValueKey('campaign_start_confirm')),
          )
          .onPressed,
      isNull,
    );
    await tester.tap(find.text('Tillbaka till brevet'));
    await tester.pumpAndSettle();
    expect(await blocked, isFalse);
  });

  testWidgets(
    'Cancelling an active campaign explains the provider boundary and retained history',
    (tester) async {
      late BuildContext context;
      await tester.pumpWidget(
        MaterialApp(
          home: Builder(
            builder: (value) {
              context = value;
              return const Scaffold();
            },
          ),
        ),
      );
      final result = showActiveCampaignCancelDialog(context);
      await tester.pumpAndSettle();

      expect(find.text('Avbryt kampanjen?'), findsOneWidget);
      expect(
        find.textContaining('godkänts av e-postleverantören'),
        findsOneWidget,
      );
      expect(find.textContaining('Framtida brev stoppas'), findsOneWidget);
      expect(
        find.textContaining('tillgängligt för en ny kampanj'),
        findsOneWidget,
      );
      await tester.tap(find.byKey(const ValueKey('campaign_cancel_confirm')));
      await tester.pumpAndSettle();
      expect(await result, isTrue);
    },
  );

  testWidgets('The dialog contains no channel selector or address field', (
    tester,
  ) async {
    final controller = CampaignPanelController();
    addTearDown(controller.dispose);
    await tester.pumpWidget(
      _host(OfferCampaignPanel(controller: controller, onChanged: () {})),
    );
    await tester.tap(find.text('Kampanj'));
    await tester.pumpAndSettle();

    expect(find.byKey(const ValueKey('campaign_starts_at')), findsOneWidget);
    expect(find.byKey(const ValueKey('campaign_ends_at')), findsOneWidget);
    expect(find.text('Alla aktiva elever'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('campaign_audience_kind')));
    await tester.pumpAndSettle();
    expect(find.text('Alla medlemmar'), findsWidgets);
    expect(find.text('Mina elever'), findsWidgets);
    await tester.tap(find.text('Mina elever').last);
    await tester.pumpAndSettle();
    expect(controller.audienceKind, CampaignAudienceKind.ownLearners);
    expect(
      find.byKey(const ValueKey('campaign_add_occurrence')),
      findsOneWidget,
    );
    expect(find.text('Utskicksdagar'), findsOneWidget);

    expect(find.text('Push'), findsNothing);
    expect(find.text('E-post'), findsNothing);
    expect(find.text('Kanal'), findsNothing);

    expect(find.text('E-postadress'), findsNothing);
  });

  test('An empty dialog represents no campaign', () {
    final controller = CampaignPanelController();
    addTearDown(controller.dispose);
    expect(controller.isEmpty, isTrue);
    expect(controller.toDraft(), isNull);
  });

  test('An incomplete campaign explains what is missing before a request can fail', () {
    final controller = CampaignPanelController();
    addTearDown(controller.dispose);
    controller.expanded = true;
    expect(controller.isEmpty, isFalse);
    expect(controller.validate(), 'Välj kampanjens start och slut.');

    final now = DateTime.now();
    controller.startsAt = now;
    controller.endsAt = now.subtract(const Duration(days: 1));
    expect(controller.validate(), 'Kampanjens slut måste ligga efter starten.');

    controller.endsAt = now.add(const Duration(days: 7));
    expect(controller.validate(), isNull);
    expect(controller.validateLetter(), 'Skriv en ämnesrad.');

    controller.subject.text = 'Ämne';
    controller.heading.text = 'Hej';
    controller.body.text = 'Text';
    controller.ctaLabel.text = 'Visa';
    expect(controller.validateLetter(), isNull);
    expect(controller.toDraft(), isNotNull);
    expect(
      controller.toDraft()!.audienceKind,
      CampaignAudienceKind.allActiveLearners,
    );
  });

  testWidgets('The review shows both counts before sending', (
    tester,
  ) async {
    late BuildContext hostContext;
    await tester.pumpWidget(
      MaterialApp(
        home: Builder(
          builder: (context) {
            hostContext = context;
            return const Scaffold(body: SizedBox.shrink());
          },
        ),
      ),
    );

    final future = showCampaignReviewDialog(
      hostContext,
      campaign: _campaign(total: 103, suppressed: 12, reachable: 89),
    );
    await tester.pumpAndSettle();

    expect(find.text('Målgrupp: Alla medlemmar'), findsOneWidget);
    expect(find.text('89 av 103 får brevet'), findsOneWidget);
    expect(
      find.text('12 undantas på grund av kursägande och får inget brev.'),
      findsOneWidget,
    );
    expect(find.byKey(const ValueKey('campaign_send_confirm')), findsOneWidget);

    await tester.tap(find.text('Inte nu'));
    await tester.pumpAndSettle();
    expect(await future, isFalse);
  });

  test('A zero suppression count remains visible', () {
    const none = CampaignAudienceSummary(
      total: 103,
      suppressedOwnership: 0,
      reachable: 103,
      withoutEmail: 0,
    );
    expect(none.summaryLine, '103 av 103 får brevet.');

    const some = CampaignAudienceSummary(
      total: 103,
      suppressedOwnership: 12,
      reachable: 89,
      withoutEmail: 2,
    );
    expect(
      some.summaryLine,
      '89 av 103 får brevet. 12 undantas på grund av kursägande. '
      '2 saknar e-postadress.',
    );
  });

  test('The delivery receipt shows both restrictions', () {
    const result = CampaignDispatchResult(
      queued: 87,
      suppressedOwnership: 12,
      suppressedConsent: 4,
      audienceTotal: 103,
    );
    expect(
      result.summaryLine,
      'Brevet är på väg till 87 mottagare. 12 undantas på grund av kursägande. '
      '4 har tackat nej till lärarutskick.',
    );
  });


  test('An existing campaign populates the dialog', () {
    final controller = CampaignPanelController.fromCampaign(
      _campaign(total: 3, suppressed: 1, reachable: 2),
    );
    addTearDown(controller.dispose);

    expect(controller.campaignId, 'campaign-1');
    expect(controller.subject.text, 'Ämne');
    expect(controller.title.text, 'Titel');
    expect(controller.heading.text, 'Hej');
    expect(controller.body.text, 'Text');
    expect(controller.paragraphSecondary.text, 'Andra');
    expect(controller.ctaLabel.text, 'Visa');
    expect(controller.startsAt, isNotNull);
    expect(controller.endsAt, isNotNull);
    expect(controller.expanded, isTrue);
    expect(controller.isEmpty, isFalse);
  });

  test('Unknown lifecycle_status values lock the derived state', () {
    expect(CampaignPanelMode.fromCampaign(null), CampaignPanelMode.none);
    for (final (status, expected) in <(String, CampaignPanelMode)>[
      ('draft', CampaignPanelMode.draft),
      ('sending', CampaignPanelMode.running),
      ('sent', CampaignPanelMode.sent),
      ('elapsed', CampaignPanelMode.elapsed),
      ('cancelled', CampaignPanelMode.elapsed),
    ]) {
      final campaign = _campaignWithStatus(status);
      expect(
        CampaignPanelMode.fromCampaign(campaign),
        expected,
        reason: status,
      );
    }
    expect(CampaignPanelMode.none.isEditable, isTrue);
    expect(CampaignPanelMode.draft.isEditable, isTrue);
    expect(CampaignPanelMode.sent.isEditable, isFalse);
    expect(CampaignPanelMode.elapsed.isEditable, isFalse);
    expect(CampaignPanelMode.unknown.isEditable, isFalse);
  });

  testWidgets('Four distinct messages distinguish empty and unknown states', (
    tester,
  ) async {
    final subtitles = <CampaignPanelMode, String>{};
    for (final mode in <CampaignPanelMode>[
      CampaignPanelMode.unknown,
      CampaignPanelMode.none,
      CampaignPanelMode.draft,
      CampaignPanelMode.sent,
      CampaignPanelMode.elapsed,
    ]) {
      final controller = mode == CampaignPanelMode.none
          ? CampaignPanelController()
          : CampaignPanelController.fromCampaign(
              _campaign(total: 3, suppressed: 1, reachable: 2),
            );
      addTearDown(controller.dispose);
      await tester.pumpWidget(
        _host(
          OfferCampaignPanel(
            controller: controller,
            mode: mode,
            onChanged: () {},
          ),
        ),
      );
      await tester.pump();
      final subtitle = tester.widget<Text>(
        find.byKey(const ValueKey('offer_campaign_panel_subtitle')),
      );
      subtitles[mode] = subtitle.data ?? '';
    }

    expect(subtitles.values.toSet().length, subtitles.length);
    expect(subtitles[CampaignPanelMode.unknown], contains('Hämtar'));
    expect(subtitles[CampaignPanelMode.none], contains('Valfritt'));
    expect(subtitles[CampaignPanelMode.draft], contains('Utkast'));
    expect(subtitles[CampaignPanelMode.sent], contains('kan inte ändras'));
    expect(subtitles[CampaignPanelMode.elapsed], contains('Avslutad'));
  });

  testWidgets('A sent campaign explains the lock and offers no fields', (
    tester,
  ) async {
    final controller = CampaignPanelController.fromCampaign(
      _campaignWithStatus('sent'),
    );
    addTearDown(controller.dispose);
    await tester.pumpWidget(
      _host(
        OfferCampaignPanel(
          controller: controller,
          mode: CampaignPanelMode.sent,
          onChanged: () {},
        ),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.byType(TextField), findsNothing);
    expect(find.byKey(const ValueKey('campaign_locked')), findsOneWidget);
    expect(find.textContaining('Brevet har redan gått ut'), findsOneWidget);
    expect(find.text('Ämne'), findsOneWidget);
    expect(find.text('Ämnesrad'), findsOneWidget);
  });

  testWidgets('Review includes both the email and the counts', (tester) async {
    late BuildContext ctx;
    await tester.pumpWidget(
      MaterialApp(
        home: Builder(
          builder: (context) {
            ctx = context;
            return const SizedBox.shrink();
          },
        ),
      ),
    );
    unawaited(
      showCampaignReviewDialog(
        ctx,
        campaign: _campaign(total: 3, suppressed: 1, reachable: 2),
      ),
    );
    await tester.pumpAndSettle();

    expect(
      find.byKey(const ValueKey('campaign_review_letter')),
      findsOneWidget,
    );
    expect(find.textContaining('Ämnesrad: Ämne'), findsOneWidget);
    expect(find.text('Titel'), findsOneWidget);
    expect(find.text('Hej'), findsOneWidget);
    expect(find.text('Text'), findsOneWidget);
    expect(find.text('Visa'), findsOneWidget);
  });

  testWidgets('Review offers a test delivery and identifies its destination', (
    tester,
  ) async {
    late BuildContext ctx;
    var previewCalls = 0;
    await tester.pumpWidget(
      MaterialApp(
        home: Builder(
          builder: (context) {
            ctx = context;
            return const SizedBox.shrink();
          },
        ),
      ),
    );
    unawaited(
      showCampaignReviewDialog(
        ctx,
        campaign: _campaign(total: 3, suppressed: 1, reachable: 2),
        onPreview: () async {
          previewCalls += 1;
          return CampaignPreviewResult(
            sentTo: 'demo-8485b77@example.invalid',
            campaign: _campaign(
              total: 3,
              suppressed: 1,
              reachable: 2,
              previewCurrent: true,
            ),
          );
        },
      ),
    );
    await tester.pumpAndSettle();

    await tester.tap(find.byKey(const ValueKey('campaign_review_preview')));
    await tester.pumpAndSettle();

    expect(previewCalls, 1);
    expect(
      find.byKey(const ValueKey('campaign_review_preview_sent')),
      findsOneWidget,
    );
    expect(find.textContaining('demo-8485b77@example.invalid'), findsOneWidget);
    expect(find.textContaining('Ingen medlem fick det'), findsOneWidget);
    expect(find.byKey(const ValueKey('campaign_send_confirm')), findsOneWidget);
  });

  testWidgets('The empty state offers one action to save and send a test', (
    tester,
  ) async {
    final controller = CampaignPanelController()..expanded = true;
    _seedOccurrence(controller);
    addTearDown(controller.dispose);
    var calls = 0;
    await tester.pumpWidget(
      _host(
        OfferCampaignPanel(
          controller: controller,
          mode: CampaignPanelMode.none,
          onChanged: () {},
          onPreview: () async {
            calls += 1;
          },
        ),
      ),
    );
    await tester.pumpAndSettle();

    final action = find.byKey(const ValueKey('campaign_preview_send'));
    expect(action, findsOneWidget);
    expect(
      find.text('Spara brevet och skicka prov till mig själv'),
      findsOneWidget,
    );
    expect(tester.widget<FilledButton>(action).onPressed, isNotNull);
    await tester.ensureVisible(action);
    await tester.pumpAndSettle();
    await tester.tap(action);
    await tester.pump();
    expect(calls, 1);
  });

  testWidgets(
    'The selected day composer follows the standard order without an email heading',
    (tester) async {
      final controller = CampaignPanelController()..expanded = true;
      _seedOccurrence(controller);
      addTearDown(controller.dispose);
      await tester.pumpWidget(
        _host(
          OfferCampaignPanel(
            controller: controller,
            mode: CampaignPanelMode.draft,
            onChanged: () {},
            onGenerate: () async {},
            onScheduleReplace: (_) async {},
            onSelectOccurrence: (_) async {},
            onPreview: () async {},
          ),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.text('Generera kampanj'), findsOneWidget);
      expect(find.text('Utskicksdagar'), findsOneWidget);
      expect(find.text('6 september kl. 18:00'), findsWidgets);
      expect(find.byKey(const ValueKey('campaign_subject')), findsOneWidget);
      expect(find.byKey(const ValueKey('campaign_heading')), findsOneWidget);
      expect(find.byKey(const ValueKey('campaign_body')), findsOneWidget);
      expect(find.byKey(const ValueKey('campaign_title')), findsNothing);
      expect(find.text('Rubrik i brevet'), findsNothing);

      final audienceY = tester.getTopLeft(find.text('Målgrupp').last).dy;
      final generateY = tester.getTopLeft(find.text('Generera kampanj')).dy;
      final daysY = tester.getTopLeft(find.text('Utskicksdagar')).dy;
      final letterY = tester.getTopLeft(find.text('Brev')).dy;
      expect(generateY, greaterThan(audienceY));
      expect(daysY, greaterThan(generateY));
      expect(letterY, greaterThan(daysY));
    },
  );

  testWidgets('Generation without a delivery day supports the default Swedish text', (
    tester,
  ) async {
    final controller = CampaignPanelController()..expanded = true;
    addTearDown(controller.dispose);
    var calls = 0;
    await tester.pumpWidget(
      _host(
        OfferCampaignPanel(
          controller: controller,
          mode: CampaignPanelMode.none,
          onChanged: () {},
          onGenerate: () async => calls += 1,
          generationMessage:
              'Välj minst ett utskickstillfälle innan du genererar kampanjen.',
        ),
      ),
    );
    await tester.pumpAndSettle();
    final action = find.byKey(const ValueKey('campaign_generate'));
    await tester.ensureVisible(action);
    await tester.tap(action);
    await tester.pump();
    expect(calls, 1);
    expect(
      find.text(
        'Välj minst ett utskickstillfälle innan du genererar kampanjen.',
      ),
      findsOneWidget,
    );
  });

  testWidgets('The saved draft offers discard on the same screen', (
    tester,
  ) async {
    final controller = CampaignPanelController.fromCampaign(
      _campaign(total: 3, suppressed: 1, reachable: 2),
    );
    addTearDown(controller.dispose);
    var discardCalls = 0;
    await tester.pumpWidget(
      _host(
        OfferCampaignPanel(
          controller: controller,
          mode: CampaignPanelMode.draft,
          onChanged: () {},
          onPreview: () async {},
          onDiscard: () async {
            discardCalls += 1;
          },
        ),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.textContaining('Kampanjen tas inte bort'), findsOneWidget);
    expect(
      find.textContaining('tillgängligt för en ny kampanj'),
      findsOneWidget,
    );
    final discardAction = find.byKey(const ValueKey('campaign_discard_draft'));
    await tester.ensureVisible(discardAction);
    await tester.pumpAndSettle();
    await tester.tap(discardAction);
    await tester.pump();
    expect(discardCalls, 1);
  });

  test('Each preview failure has a distinct Swedish message', () {
    expect(
      campaignPreviewErrorMessage(
        'campaign_preview_unavailable',
        draftWasSaved: true,
      ),
      allOf(
        contains('Utkastet är sparat'),
        contains('provet är inte tillgängligt'),
      ),
    );
    expect(
      campaignPreviewErrorMessage(
        'campaign_preview_send_failed',
        draftWasSaved: true,
      ),
      allOf(
        contains('Utkastet är sparat'),
        contains('provbrevet kunde inte skickas'),
      ),
    );
    expect(
      campaignPreviewErrorMessage(null, draftWasSaved: false),
      contains('provet kunde inte skickas'),
    );
  });

  test('Daylight saving errors identify Stockholm and the clock change', () {
    expect(
      campaignScheduleErrorMessage('campaign_occurrence_time_nonexistent'),
      allOf(contains('finns inte i Stockholm'), contains('sommartidsbytet')),
    );
    expect(
      campaignScheduleErrorMessage('campaign_occurrence_time_ambiguous'),
      allOf(contains('två gånger i Stockholm'), contains('sommartidsbytet')),
    );
  });

  testWidgets(
    'Test delivery and launch exchange prominence without blocking launch',
    (tester) async {
      for (final current in <bool>[false, true]) {
        final controller = CampaignPanelController.fromCampaign(
          _campaignWithStatus('draft', contentSourceKind: 'occurrence'),
        );
        _seedOccurrence(controller);
        controller.applyOccurrenceLetter(
          CampaignOccurrenceLetter(
            occurrenceId: 'occurrence-1',
            ordinal: 1,
            letter: const CampaignLetterDraft(
              subject: 'Ämne',
              title: '',
              heading: 'Hej',
              body: 'Text',
              paragraphSecondary: 'Andra',
              ctaLabel: 'Visa',
            ),
            revision: 1,
            contentHash: 'b',
            etag: '"etag"',
            provenance: 'manual',
            previewCurrent: current,
          ),
        );
        addTearDown(controller.dispose);
        var starts = 0;
        await tester.pumpWidget(
          _host(
            Column(
              children: [
                OfferCampaignPanel(
                  controller: controller,
                  mode: CampaignPanelMode.draft,
                  onChanged: () {},
                  onPreview: () async {},
                ),
                OccurrenceCampaignStartButton(
                  previewCurrent: controller.previewCurrent,
                  busy: false,
                  onPressed: () => starts += 1,
                ),
              ],
            ),
          ),
        );
        await tester.pumpAndSettle();
        final preview = find.byKey(const ValueKey('campaign_preview_send'));
        final start = find.byKey(const ValueKey('campaign_start'));
        await tester.ensureVisible(preview);
        await tester.pumpAndSettle();
        expect(
          tester.widget<Widget>(preview),
          current ? isA<OutlinedButton>() : isA<FilledButton>(),
        );
        expect(
          tester.widget<Widget>(start),
          current ? isA<FilledButton>() : isA<OutlinedButton>(),
        );
        await tester.tap(start);
        await tester.pump();
        expect(starts, 1);
      }
    },
  );

  testWidgets('A new personal test enables delivery to members', (
    tester,
  ) async {
    late BuildContext context;
    final campaign = _campaign(total: 3, suppressed: 1, reachable: 2);
    await tester.pumpWidget(
      MaterialApp(
        home: Builder(
          builder: (value) {
            context = value;
            return const SizedBox.shrink();
          },
        ),
      ),
    );
    final result = showCampaignReviewDialog(
      context,
      campaign: campaign,
      onPreview: () async => CampaignPreviewResult(
        sentTo: 'demo-8485b77@example.invalid',
        campaign: _campaign(
          total: 3,
          suppressed: 1,
          reachable: 2,
          previewCurrent: true,
        ),
      ),
    );
    await tester.pumpAndSettle();

    final preview = find.byKey(const ValueKey('campaign_review_preview'));
    final send = find.byKey(const ValueKey('campaign_send_confirm'));
    expect(tester.widget<Widget>(preview), isA<FilledButton>());
    expect(tester.widget<FilledButton>(send).onPressed, isNull);
    await tester.tap(preview);
    await tester.pumpAndSettle();
    expect(tester.widget<FilledButton>(send).onPressed, isNotNull);
    await tester.tap(send);
    await tester.pumpAndSettle();
    expect(await result, isTrue);
  });

  testWidgets(
    'A current test makes member delivery primary and test delivery secondary',
    (tester) async {
      late BuildContext context;
      await tester.pumpWidget(
        MaterialApp(
          home: Builder(
            builder: (value) {
              context = value;
              return const SizedBox.shrink();
            },
          ),
        ),
      );
      unawaited(
        showCampaignReviewDialog(
          context,
          campaign: _campaign(
            total: 3,
            suppressed: 1,
            reachable: 2,
            previewCurrent: true,
          ),
          onPreview: () async => CampaignPreviewResult(
            sentTo: 'demo-8485b77@example.invalid',
            campaign: _campaign(
              total: 3,
              suppressed: 1,
              reachable: 2,
              previewCurrent: true,
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();

      expect(
        tester.widget<Widget>(
          find.byKey(const ValueKey('campaign_review_preview')),
        ),
        isA<OutlinedButton>(),
      );
      final send = find.byKey(const ValueKey('campaign_send_confirm'));
      expect(tester.widget<Widget>(send), isA<FilledButton>());
      expect(tester.widget<FilledButton>(send).onPressed, isNotNull);
    },
  );

  testWidgets('A successful test changes the primary action in the dialog', (
    tester,
  ) async {
    late BuildContext context;
    await tester.pumpWidget(
      MaterialApp(
        home: Builder(
          builder: (value) {
            context = value;
            return const SizedBox.shrink();
          },
        ),
      ),
    );
    unawaited(
      showCampaignReviewDialog(
        context,
        campaign: _campaign(total: 3, suppressed: 1, reachable: 2),
        onPreview: () async => CampaignPreviewResult(
          sentTo: 'demo-8485b77@example.invalid',
          campaign: _campaign(
            total: 3,
            suppressed: 1,
            reachable: 2,
            previewCurrent: true,
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();
    final preview = find.byKey(const ValueKey('campaign_review_preview'));
    expect(tester.widget<Widget>(preview), isA<FilledButton>());

    await tester.tap(preview);
    await tester.pumpAndSettle();
    expect(
      tester.widget<Widget>(
        find.byKey(const ValueKey('campaign_review_preview')),
      ),
      isA<OutlinedButton>(),
    );
    expect(
      tester.widget<Widget>(
        find.byKey(const ValueKey('campaign_send_confirm')),
      ),
      isA<FilledButton>(),
    );
  });

  testWidgets('A running campaign allows cancellation', (tester) async {
    var cancelled = false;
    final controller = CampaignPanelController.fromCampaign(
      _campaignWithStatus('sending'),
    );
    await tester.pumpWidget(
      _host(
        OfferCampaignPanel(
          controller: controller,
          mode: CampaignPanelMode.running,
          onChanged: () {},
          onCancel: () async => cancelled = true,
        ),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('Avbryt kampanjen'), findsWidgets);
    expect(find.textContaining('Brev som redan har godkänts'), findsOneWidget);
    expect(find.textContaining('Framtida brev stoppas'), findsOneWidget);
    final cancel = find.byKey(const ValueKey('campaign_cancel_active'));
    await tester.ensureVisible(cancel);
    await tester.tap(cancel);
    await tester.pump();
    expect(cancelled, isTrue);
  });

  testWidgets('A locked explicit campaign shows delivery status without the legacy heading', (
    tester,
  ) async {
    String? selected;
    final controller = CampaignPanelController.fromCampaign(
      _campaignWithStatus('sending', contentSourceKind: 'occurrence'),
    );
    controller.applySchedule(
      CampaignSchedule(
        campaignId: 'campaign-1',
        revision: 2,
        scheduleHash: List<String>.filled(64, 'a').join(),
        items: <CampaignOccurrence>[
          CampaignOccurrence(
            id: 'occurrence-1',
            ordinal: 1,
            localDate: DateTime(2026, 9, 6),
            hour: 18,
            minute: 0,
            lifecycleStatus: 'completed',
            eligibleCount: 3,
            sentCount: 2,
            failedCount: 1,
          ),
          CampaignOccurrence(
            id: 'occurrence-2',
            ordinal: 2,
            localDate: DateTime(2026, 9, 9),
            hour: 9,
            minute: 30,
            lifecycleStatus: 'planned',
          ),
        ],
      ),
    );
    controller.applyOccurrenceLetter(
      const CampaignOccurrenceLetter(
        occurrenceId: 'occurrence-1',
        ordinal: 1,
        letter: CampaignLetterDraft(
          subject: 'Första brevet',
          title: '',
          heading: 'Hej',
          body: 'Text',
          paragraphSecondary: 'Vi ses.',
          ctaLabel: 'Visa erbjudandet',
        ),
        revision: 1,
        etag: '"etag"',
        previewCurrent: true,
      ),
    );
    addTearDown(controller.dispose);

    await tester.pumpWidget(
      _host(
        OfferCampaignPanel(
          controller: controller,
          mode: CampaignPanelMode.running,
          onChanged: () {},
          onSelectOccurrence: (value) async => selected = value,
        ),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('Rubrik i brevet'), findsNothing);
    expect(find.textContaining('Genomförd · 2 skickade'), findsWidgets);
    expect(
      find.textContaining('godkändes av e-postleverantören'),
      findsOneWidget,
    );
    final second = find.byKey(
      const ValueKey('campaign_locked_occurrence_occurrence-2'),
    );
    await tester.ensureVisible(second);
    await tester.tap(second);
    await tester.pump();
    expect(selected, 'occurrence-2');
  });

  testWidgets('Cancelled campaign history shows occurrence and delivery results', (
    tester,
  ) async {
    final campaign = OfferCampaign(
      id: 'cancelled-1',
      specialOfferId: 'offer-1',
      startsAt: DateTime(2026, 9, 3),
      endsAt: DateTime(2026, 9, 12),
      audienceKind: CampaignAudienceKind.allMembers,
      lifecycleStatus: 'cancelled',
      letter: const CampaignLetterDraft(
        subject: '',
        title: '',
        heading: '',
        body: '',
        paragraphSecondary: '',
        ctaLabel: '',
      ),
      audience: CampaignAudienceSummary.empty,
      cancelledAt: DateTime(2026, 9, 7),
      contentSourceKind: 'occurrence',
    );
    final schedule = CampaignSchedule(
      campaignId: campaign.id,
      revision: 1,
      scheduleHash: List<String>.filled(64, 'b').join(),
      items: <CampaignOccurrence>[
        CampaignOccurrence(
          id: 'done',
          ordinal: 1,
          localDate: DateTime(2026, 9, 5),
          hour: 18,
          minute: 0,
          lifecycleStatus: 'completed',
          eligibleCount: 3,
          sentCount: 2,
          failedCount: 1,
        ),
        CampaignOccurrence(
          id: 'stopped',
          ordinal: 2,
          localDate: DateTime(2026, 9, 9),
          hour: 18,
          minute: 0,
          lifecycleStatus: 'cancelled',
          eligibleCount: 3,
          stoppedCount: 3,
        ),
      ],
    );
    await tester.pumpWidget(
      _host(
        CancelledCampaignHistoryCard(campaign: campaign, schedule: schedule),
      ),
    );

    expect(find.textContaining('finns kvar som historik'), findsOneWidget);
    expect(find.textContaining('1 utskick genomfördes'), findsOneWidget);
    expect(find.textContaining('2 skickade, 1 misslyckades'), findsOneWidget);
    expect(find.textContaining('3 stoppades'), findsOneWidget);
  });
}

OfferCampaign _campaignWithStatus(
  String status, {
  String contentSourceKind = 'legacy_campaign',
}) {
  final now = DateTime.now();
  return OfferCampaign(
    id: 'campaign-1',
    specialOfferId: 'offer-1',
    startsAt: now,
    endsAt: now.add(const Duration(days: 7)),
    audienceKind: CampaignAudienceKind.allMembers,
    lifecycleStatus: status,
    letter: const CampaignLetterDraft(
      subject: 'Ämne',
      title: 'Titel',
      heading: 'Hej',
      body: 'Text',
      paragraphSecondary: 'Andra',
      ctaLabel: 'Visa',
    ),
    audience: const CampaignAudienceSummary(
      total: 3,
      suppressedOwnership: 1,
      reachable: 2,
      withoutEmail: 0,
    ),
    contentSourceKind: contentSourceKind,
  );
}
