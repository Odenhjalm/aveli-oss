library;

import 'package:flutter/material.dart';

import 'package:aveli/features/studio/data/offer_campaign_models.dart';

class CampaignDraft {
  const CampaignDraft({
    required this.startsAt,
    required this.endsAt,
    required this.audienceKind,
    required this.contentSourceKind,
    this.letter,
  });

  final DateTime startsAt;
  final DateTime endsAt;
  final CampaignAudienceKind audienceKind;
  final String contentSourceKind;
  final CampaignLetterDraft? letter;
}

enum CampaignPanelMode {
  unknown,

  none,

  draft,

  running,

  sent,

  elapsed;

  bool get isEditable =>
      this == CampaignPanelMode.none || this == CampaignPanelMode.draft;

  bool get hasCampaign =>
      this == CampaignPanelMode.draft ||
      this == CampaignPanelMode.running ||
      this == CampaignPanelMode.sent ||
      this == CampaignPanelMode.elapsed;

  static CampaignPanelMode fromCampaign(OfferCampaign? campaign) {
    if (campaign == null) return CampaignPanelMode.none;
    return switch (campaign.lifecycleStatus) {
      'draft' => CampaignPanelMode.draft,
      'sending' => CampaignPanelMode.running,
      'sent' => CampaignPanelMode.sent,
      'elapsed' => CampaignPanelMode.elapsed,
      _ => CampaignPanelMode.elapsed,
    };
  }
}

class CampaignPanelController {
  CampaignPanelController();

  factory CampaignPanelController.fromCampaign(OfferCampaign campaign) {
    final controller = CampaignPanelController();
    controller.campaignId = campaign.id;
    controller.startsAt = campaign.startsAt;
    controller.endsAt = campaign.endsAt;
    controller.audienceKind = campaign.audienceKind;
    controller.pendingLegacyPromotion =
        campaign.isDraft && !campaign.usesOccurrenceContent;
    controller.contentSourceKind = campaign.isDraft
        ? 'occurrence'
        : campaign.contentSourceKind;
    controller.scheduleRevision = campaign.occurrenceScheduleRevision;
    controller.scheduleHash = campaign.occurrenceScheduleHash;
    controller.subject.text = campaign.letter.subject;
    controller.title.text = campaign.letter.title;
    controller.heading.text = campaign.letter.heading;
    controller.body.text = campaign.letter.body;
    controller.paragraphSecondary.text = campaign.letter.paragraphSecondary;
    controller.ctaLabel.text = campaign.letter.ctaLabel;
    controller.previewCurrent = campaign.previewCurrent;
    controller.expanded = true;
    return controller;
  }

  String? campaignId;

  String contentSourceKind = 'occurrence';
  bool pendingLegacyPromotion = false;

  final subject = TextEditingController();
  final title = TextEditingController();
  final heading = TextEditingController();
  final body = TextEditingController();
  final paragraphSecondary = TextEditingController(
    text: 'Du hittar erbjudandet i appen.',
  );
  final ctaLabel = TextEditingController(text: 'Visa erbjudandet');

  bool expanded = false;
  DateTime? startsAt;
  DateTime? endsAt;
  CampaignAudienceKind audienceKind = CampaignAudienceKind.allActiveLearners;
  bool previewCurrent = false;
  int scheduleRevision = 0;
  String? scheduleHash;
  List<CampaignOccurrence> occurrences = const <CampaignOccurrence>[];
  CampaignOccurrenceLetter? selectedLetter;
  bool occurrenceLetterDirty = false;
  final copyIssuesByOccurrence = <String, List<CampaignCopyIssue>>{};

  bool get usesOccurrenceContent => contentSourceKind == 'occurrence';

  CampaignOccurrence? get selectedOccurrence {
    final selectedId = selectedLetter?.occurrenceId;
    for (final occurrence in occurrences) {
      if (occurrence.id == selectedId) return occurrence;
    }
    return null;
  }

  bool get isEmpty =>
      !expanded &&
      startsAt == null &&
      endsAt == null &&
      subject.text.trim().isEmpty &&
      body.text.trim().isEmpty;

  String? validate() {
    if (startsAt == null || endsAt == null) {
      return 'Välj kampanjens start och slut.';
    }
    if (!endsAt!.isAfter(startsAt!)) {
      return 'Kampanjens slut måste ligga efter starten.';
    }
    if (endsAt!.isBefore(DateTime.now())) {
      return 'Kampanjens slut har redan passerat.';
    }
    if (!usesOccurrenceContent) {
      return validateLetter(includeLegacyTitle: true);
    }
    return null;
  }

  String? validateLetter({bool includeLegacyTitle = false}) {
    for (final field in <(String, TextEditingController)>[
      ('en ämnesrad', subject),
      if (includeLegacyTitle) ('en rubrik i brevet', title),
      ('en rubrik', heading),
      ('en brödtext', body),
      ('en avslutande mening', paragraphSecondary),
      ('en text på knappen', ctaLabel),
    ]) {
      if (field.$2.text.trim().isEmpty) return 'Skriv ${field.$1}.';
    }
    return null;
  }

  CampaignLetterDraft currentLetterDraft() => CampaignLetterDraft(
    subject: subject.text.trim(),
    title: usesOccurrenceContent ? '' : title.text.trim(),
    heading: heading.text.trim(),
    body: body.text.trim(),
    paragraphSecondary: paragraphSecondary.text.trim(),
    ctaLabel: ctaLabel.text.trim(),
  );

  CampaignLetterDraft legacyLetterDraft() => CampaignLetterDraft(
    subject: subject.text.trim(),
    title: title.text.trim(),
    heading: heading.text.trim(),
    body: body.text.trim(),
    paragraphSecondary: paragraphSecondary.text.trim(),
    ctaLabel: ctaLabel.text.trim(),
  );

  void applySchedule(CampaignSchedule schedule) {
    scheduleRevision = schedule.revision;
    scheduleHash = schedule.scheduleHash;
    occurrences = schedule.items;
    final ids = occurrences.map((occurrence) => occurrence.id).toSet();
    copyIssuesByOccurrence.removeWhere((id, _) => !ids.contains(id));
  }

  void applyOccurrenceLetter(CampaignOccurrenceLetter letter) {
    subject.text = letter.letter.subject;
    heading.text = letter.letter.heading;
    body.text = letter.letter.body;
    paragraphSecondary.text = letter.letter.paragraphSecondary;
    ctaLabel.text = letter.letter.ctaLabel;
    selectedLetter = letter;
    copyIssuesByOccurrence[letter.occurrenceId] = letter.copyIssues;
    previewCurrent = letter.previewCurrent;
    occurrenceLetterDirty = false;
  }

  void markOccurrenceLetterDirty() {
    if (usesOccurrenceContent && selectedLetter != null) {
      occurrenceLetterDirty = true;
      previewCurrent = false;
    }
  }

  CampaignDraft? toDraft() {
    if (validate() != null) return null;
    return CampaignDraft(
      startsAt: startsAt!,
      endsAt: endsAt!,
      audienceKind: audienceKind,
      contentSourceKind: contentSourceKind,
      letter: pendingLegacyPromotion
          ? legacyLetterDraft()
          : usesOccurrenceContent
          ? null
          : currentLetterDraft(),
    );
  }

  void dispose() {
    subject.dispose();
    title.dispose();
    heading.dispose();
    body.dispose();
    paragraphSecondary.dispose();
    ctaLabel.dispose();
  }
}

String formatCampaignDate(DateTime? value) {
  if (value == null) return 'Välj datum';
  final month = value.month.toString().padLeft(2, '0');
  final day = value.day.toString().padLeft(2, '0');
  return '${value.year}-$month-$day';
}

String formatStockholmOccurrence(CampaignOccurrence occurrence) {
  const months = <String>[
    'januari',
    'februari',
    'mars',
    'april',
    'maj',
    'juni',
    'juli',
    'augusti',
    'september',
    'oktober',
    'november',
    'december',
  ];
  final time =
      '${occurrence.hour.toString().padLeft(2, '0')}:'
      '${occurrence.minute.toString().padLeft(2, '0')}';
  return '${occurrence.localDate.day} ${months[occurrence.localDate.month - 1]} '
      'kl. $time';
}

String campaignOccurrenceStatusLabel(String status) => switch (status) {
  'planned' => 'Planerad',
  'materialized' => 'Skickas',
  'completed' => 'Genomförd',
  'missed' => 'Missad',
  'cancelled' => 'Stoppad',
  _ => 'Okänd',
};

String describeCampaignCopyIssue(CampaignCopyIssue issue) {
  final field = switch (issue.field) {
    'subject' => 'Ämnesrad',
    'heading' => 'Rubrik',
    'body' => 'Brödtext',
    'paragraph_secondary' => 'Avslutande mening',
    'cta_label' => 'Text på knappen',
    _ => 'Brevtext',
  };
  final phrase = issue.phrase.isEmpty ? '' : ' ”${issue.phrase}”';
  return '$field$phrase. ${issue.message}';
}

const campaignPreviewRequiredMessage =
    'Skicka ett prov till dig själv från minst ett av kampanjens brev. '
    'Om brevet eller erbjudandets bild har ändrats behöver du skicka ett nytt prov.';

String campaignGenerationMessage(CampaignGenerationResult result) {
  if (result.status == 'accepted' || result.status == 'running') {
    return 'Genereringen pågår. Öppna kampanjen igen om en stund för att se breven.';
  }
  final saved = result.items
      .where((item) => item['status'] == 'persisted')
      .length;
  final protected = result.items
      .where((item) => item['status'] == 'protected')
      .length;
  final failed = result.items.length - saved - protected;
  if (protected > 0) {
    return [
      if (saved > 0) '$saved brev sparades.',
      protected == 1
          ? 'Ditt sparade brev behölls eftersom genereringen skyddar din text.'
          : 'Dina $protected sparade brev behölls eftersom genereringen skyddar din text.',
      'Välj utskicksdagen för att redigera brevet eller skicka ett prov till dig själv.',
      if (failed > 0)
        '$failed brev kunde inte genereras. Öppna de dagarna och skriv breven.',
    ].join(' ');
  }
  if (result.status == 'completed' && failed == 0) {
    return 'Kampanjbreven har genererats.';
  }
  if (result.status == 'partial') {
    return '$saved brev sparades. $failed brev kunde inte genereras. '
        'Välj utskicksdagarna som saknar brev och skriv eller generera breven igen.';
  }
  return 'Kampanjbreven kunde inte genereras. Välj en utskicksdag och skriv brevet eller försök generera igen.';
}

String campaignOccurrenceAccounting(CampaignOccurrence occurrence) {
  final pending =
      occurrence.eligibleCount -
      occurrence.sentCount -
      occurrence.failedCount -
      occurrence.stoppedCount;
  final parts = <String>[
    '${occurrence.sentCount} skickade',
    if (occurrence.failedCount > 0) '${occurrence.failedCount} misslyckades',
    if (occurrence.stoppedCount > 0) '${occurrence.stoppedCount} stoppade',
    if (pending > 0) '$pending väntar',
  ];
  return '${campaignOccurrenceStatusLabel(occurrence.lifecycleStatus)} · '
      '${parts.join(', ')}';
}

String campaignPreviewErrorMessage(
  String? errorCode, {
  required bool draftWasSaved,
}) {
  final saved = draftWasSaved ? 'Utkastet är sparat, men ' : '';
  return switch (errorCode) {
    'campaign_preview_unavailable' =>
      '${saved}provet är inte tillgängligt för kampanjen just nu. '
          'Ingen medlem har fått något. Ladda om kampanjen innan du försöker igen.',
    'campaign_occurrence_preview_unavailable' =>
      '${saved}provet är inte tillgängligt för den valda utskicksdagen just nu. '
          'Ingen medlem har fått något. Spara brevet innan du försöker igen.',
    'campaign_occurrence_preview_state_conflict' =>
      '${saved}brevet ändrades medan provet skickades. Ingen medlem fick något. '
          'Spara brevet och skicka ett nytt prov.',
    'campaign_preview_send_failed' =>
      '${saved}provbrevet kunde inte skickas till din adress. '
          'Ingen medlem har fått något. Försök igen.',
    _ =>
      '${saved}provet kunde inte skickas. Ingen medlem har fått något. '
          'Försök igen.',
  };
}

String campaignScheduleErrorMessage(String? errorCode) => switch (errorCode) {
  'campaign_occurrence_time_nonexistent' =>
    'Den tiden finns inte i Stockholm på grund av sommartidsbytet. Välj en annan tid.',
  'campaign_occurrence_time_ambiguous' =>
    'Den tiden inträffar två gånger i Stockholm på grund av sommartidsbytet. Välj en annan tid.',
  'campaign_occurrence_date_duplicate' =>
    'Det får bara finnas ett utskick per kalenderdag i Stockholm.',
  'campaign_occurrence_outside_window' =>
    'Utskicksdagen måste ligga inom kampanjens tidsram.',
  'campaign_occurrence_limit_exceeded' =>
    'En kampanj kan ha högst 365 utskicksdagar.',
  'campaign_schedule_precondition_failed' =>
    'Utskicksdagarna ändrades samtidigt. Ladda om kampanjen innan du försöker igen.',
  'campaign_not_draft' => 'Kampanjen är startad. Breven är låsta.',
  _ => 'Utskicksdagarna kunde inte sparas. Ingen ändring gjordes.',
};

class OfferCampaignPanel extends StatelessWidget {
  const OfferCampaignPanel({
    super.key,
    required this.controller,
    required this.onChanged,
    this.mode = CampaignPanelMode.none,
    this.onPreview,
    this.previewInFlight = false,
    this.previewSentTo,
    this.previewError,
    this.onDiscard,
    this.discardInFlight = false,
    this.onCancel,
    this.cancelInFlight = false,
    this.onScheduleReplace,
    this.onSelectOccurrence,
    this.onGenerate,
    this.generationInFlight = false,
    this.generationMessage,
    this.occurrenceBusy = false,
  });

  final CampaignPanelController controller;
  final VoidCallback onChanged;

  final CampaignPanelMode mode;

  final Future<void> Function()? onPreview;
  final bool previewInFlight;
  final String? previewSentTo;
  final String? previewError;

  final Future<void> Function()? onDiscard;
  final bool discardInFlight;

  final Future<void> Function()? onCancel;
  final bool cancelInFlight;
  final Future<void> Function(List<CampaignOccurrence> occurrences)?
  onScheduleReplace;
  final Future<void> Function(String occurrenceId)? onSelectOccurrence;
  final Future<void> Function()? onGenerate;
  final bool generationInFlight;
  final String? generationMessage;
  final bool occurrenceBusy;

  String get _subtitle => switch (mode) {
    CampaignPanelMode.unknown => 'Hämtar kampanjen…',
    CampaignPanelMode.none =>
      controller.expanded
          ? 'Erbjudandet arkiveras automatiskt när kampanjen tar slut.'
          : 'Valfritt. Tidsram, målgrupp och ett brev.',
    CampaignPanelMode.draft =>
      'Utkast — inget brev har skickats än. Allt går att ändra.',
    CampaignPanelMode.running =>
      'Startad — utskicksdagarna, målgruppen och breven är låsta. Breven '
          'skickas automatiskt vid sina valda tider.',
    CampaignPanelMode.sent =>
      controller.usesOccurrenceContent
          ? 'Genomförd — alla utskicksdagar är klara eller missade. Breven '
                'kan inte ändras och deras resultat finns kvar som historik.'
          : 'Skickad ${formatCampaignDate(controller.startsAt)}. Brevet har '
                'gått ut till mottagarna och kan inte ändras.',
    CampaignPanelMode.elapsed =>
      'Avslutad ${formatCampaignDate(controller.endsAt)}. Kampanjen är slut '
          'och erbjudandet arkiverat.',
  };

  String get _lockReason => switch (mode) {
    CampaignPanelMode.unknown =>
      'Kampanjen är inte hämtad än, så rutan vet inte om det finns någon. '
          'Vänta tills den laddat innan du skriver något.',
    CampaignPanelMode.running =>
      'Kampanjen är startad. Breven är låsta och skickas automatiskt.',
    CampaignPanelMode.sent =>
      controller.usesOccurrenceContent
          ? 'Kampanjens alla utskicksdagar är färdiga. Breven och schemat är '
                'låsta och kan inte ändras i efterhand.'
          : 'Brevet har redan gått ut. Medlemmarna har fått ett pris och en '
                'sluttid, och de går inte att ändra i efterhand.',
    CampaignPanelMode.elapsed =>
      'Kampanjfönstret har passerat. En avslutad kampanj är historik.',
    _ => '',
  };

  Future<void> _pickDate(BuildContext context, {required bool isStart}) async {
    final now = DateTime.now();
    final initial = isStart
        ? (controller.startsAt ?? now)
        : (controller.endsAt ?? now.add(const Duration(days: 7)));
    final picked = await showDatePicker(
      context: context,
      initialDate: initial,
      firstDate: now.subtract(const Duration(days: 1)),
      lastDate: now.add(const Duration(days: 365)),
      helpText: isStart ? 'Kampanjen startar' : 'Kampanjen slutar',
      cancelText: 'Avbryt',
      confirmText: 'Välj',
    );
    if (picked == null) return;
    if (isStart) {
      controller.startsAt = DateTime(picked.year, picked.month, picked.day);
    } else {
      controller.endsAt = DateTime(
        picked.year,
        picked.month,
        picked.day,
        23,
        59,
        59,
      );
    }
    onChanged();
  }

  Future<void> _addOccurrence(BuildContext context) async {
    if (onScheduleReplace == null ||
        controller.startsAt == null ||
        controller.endsAt == null) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Välj kampanjens start och slut först.')),
      );
      return;
    }
    final start = controller.startsAt!;
    final end = controller.endsAt!;
    final initial = controller.occurrences.isEmpty
        ? start
        : controller.occurrences.last.localDate.add(const Duration(days: 1));
    final pickedDate = await showDatePicker(
      context: context,
      initialDate: initial.isAfter(end) ? end : initial,
      firstDate: DateTime(start.year, start.month, start.day),
      lastDate: DateTime(end.year, end.month, end.day),
      helpText: 'Välj utskicksdag',
      cancelText: 'Avbryt',
      confirmText: 'Välj',
    );
    if (pickedDate == null || !context.mounted) return;
    if (controller.occurrences.any(
      (item) =>
          item.localDate.year == pickedDate.year &&
          item.localDate.month == pickedDate.month &&
          item.localDate.day == pickedDate.day,
    )) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Det finns redan ett utskick den valda dagen.'),
        ),
      );
      return;
    }
    final pickedTime = await showTimePicker(
      context: context,
      initialTime: const TimeOfDay(hour: 18, minute: 0),
      helpText: 'Välj tid i Stockholm',
      cancelText: 'Avbryt',
      confirmText: 'Välj',
    );
    if (pickedTime == null) return;
    final next =
        <CampaignOccurrence>[
          ...controller.occurrences,
          CampaignOccurrence(
            id: null,
            ordinal: controller.occurrences.length + 1,
            localDate: DateTime(
              pickedDate.year,
              pickedDate.month,
              pickedDate.day,
            ),
            hour: pickedTime.hour,
            minute: pickedTime.minute,
            lifecycleStatus: 'planned',
          ),
        ]..sort((a, b) {
          final byDate = a.localDate.compareTo(b.localDate);
          if (byDate != 0) return byDate;
          return (a.hour * 60 + a.minute).compareTo(b.hour * 60 + b.minute);
        });
    await onScheduleReplace!(next);
  }

  Future<void> _removeOccurrence(CampaignOccurrence occurrence) async {
    if (onScheduleReplace == null) return;
    await onScheduleReplace!(
      controller.occurrences.where((item) => item.id != occurrence.id).toList(),
    );
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Card(
      margin: EdgeInsets.zero,
      clipBehavior: Clip.antiAlias,
      child: ExpansionTile(
        key: const ValueKey('offer_campaign_panel'),
        initiallyExpanded: controller.expanded,
        onExpansionChanged: (value) {
          controller.expanded = value;
          onChanged();
        },
        title: Row(
          children: [
            const Text('Kampanj'),
            if (mode.hasCampaign) ...[
              const SizedBox(width: 8),
              _CampaignModeChip(mode: mode),
            ],
          ],
        ),
        subtitle: Text(
          _subtitle,
          key: const ValueKey('offer_campaign_panel_subtitle'),
          style: theme.textTheme.bodySmall,
        ),
        childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 16),
        children: mode.isEditable
            ? _editableChildren(context, theme)
            : _lockedChildren(theme),
      ),
    );
  }

  List<Widget> _lockedChildren(ThemeData theme) {
    if (mode == CampaignPanelMode.unknown) {
      return [
        Row(
          key: const ValueKey('campaign_unknown'),
          children: [
            const SizedBox(
              width: 16,
              height: 16,
              child: CircularProgressIndicator(strokeWidth: 2),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Text(_lockReason, style: theme.textTheme.bodySmall),
            ),
          ],
        ),
      ];
    }
    return [
      Container(
        key: const ValueKey('campaign_locked'),
        width: double.infinity,
        padding: const EdgeInsets.all(12),
        decoration: BoxDecoration(
          color: theme.colorScheme.surfaceContainerHighest,
          borderRadius: BorderRadius.circular(8),
        ),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(
              Icons.lock_outline,
              size: 18,
              color: theme.colorScheme.outline,
            ),
            const SizedBox(width: 8),
            Expanded(
              child: Text(_lockReason, style: theme.textTheme.bodySmall),
            ),
          ],
        ),
      ),
      const SizedBox(height: 16),
      _readOnlyRow(
        'Tidsram',
        '${formatCampaignDate(controller.startsAt)} – '
            '${formatCampaignDate(controller.endsAt)}',
      ),
      _readOnlyRow('Målgrupp', controller.audienceKind.label),
      if (controller.usesOccurrenceContent) ...[
        _readOnlyRow(
          'Utskicksdagar',
          '${controller.occurrences.length} valda tider i Stockholm',
        ),
        if (controller.occurrences.isNotEmpty)
          Container(
            key: const ValueKey('campaign_locked_occurrence_navigation'),
            width: double.infinity,
            padding: const EdgeInsets.only(bottom: 14),
            child: Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                for (final occurrence in controller.occurrences)
                  ChoiceChip(
                    key: ValueKey(
                      'campaign_locked_occurrence_${occurrence.id}',
                    ),
                    selected:
                        controller.selectedLetter?.occurrenceId ==
                        occurrence.id,
                    onSelected:
                        occurrenceBusy ||
                            onSelectOccurrence == null ||
                            occurrence.id == null
                        ? null
                        : (_) => onSelectOccurrence!.call(occurrence.id!),
                    label: Text(
                      '${formatStockholmOccurrence(occurrence)} · '
                      '${campaignOccurrenceStatusLabel(occurrence.lifecycleStatus)}',
                    ),
                  ),
              ],
            ),
          ),
        if (controller.selectedOccurrence != null) ...[
          _readOnlyRow(
            'Brev',
            formatStockholmOccurrence(controller.selectedOccurrence!),
          ),
          _readOnlyRow(
            'Status',
            campaignOccurrenceAccounting(controller.selectedOccurrence!),
          ),
        ],
      ],
      _readOnlyRow('Ämnesrad', controller.subject.text),
      if (!controller.usesOccurrenceContent)
        _readOnlyRow('Rubrik i brevet', controller.title.text),
      _readOnlyRow('Rubrik', controller.heading.text),
      _readOnlyRow('Brödtext', controller.body.text),
      _readOnlyRow('Avslutande mening', controller.paragraphSecondary.text),
      _readOnlyRow('Text på knappen', controller.ctaLabel.text),
      if (controller.usesOccurrenceContent &&
          controller.selectedOccurrence != null)
        Padding(
          padding: const EdgeInsets.only(bottom: 10),
          child: Align(
            alignment: Alignment.centerLeft,
            child: Text(
              'Skickade betyder att brevet godkändes av e-postleverantören, '
              'inte att en öppning kan bevisas.',
              key: const ValueKey('campaign_occurrence_accounting_note'),
              style: theme.textTheme.bodySmall,
            ),
          ),
        ),
      if (mode == CampaignPanelMode.running && onCancel != null) ...[
        const SizedBox(height: 8),
        const Divider(),
        const SizedBox(height: 8),
        const Align(
          alignment: Alignment.centerLeft,
          child: Text(
            'Avbryt kampanjen',
            style: TextStyle(fontWeight: FontWeight.w700),
          ),
        ),
        const SizedBox(height: 4),
        Text(
          'Brev som redan har godkänts av e-postleverantören ligger kvar. '
          'Framtida brev stoppas, kampanjen behålls som avbruten historik '
          'och erbjudandet blir tillgängligt för en ny kampanj.',
          style: theme.textTheme.bodySmall,
        ),
        const SizedBox(height: 8),
        Align(
          alignment: Alignment.centerLeft,
          child: TextButton.icon(
            key: const ValueKey('campaign_cancel_active'),
            onPressed: cancelInFlight ? null : () => onCancel!(),
            style: TextButton.styleFrom(
              foregroundColor: theme.colorScheme.error,
            ),
            icon: cancelInFlight
                ? const SizedBox(
                    width: 16,
                    height: 16,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                : const Icon(Icons.stop_circle_outlined, size: 18),
            label: Text(
              cancelInFlight ? 'Avbryter kampanjen…' : 'Avbryt kampanjen',
            ),
          ),
        ),
      ],
    ];
  }

  Widget _readOnlyRow(String label, String value) {
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.only(bottom: 10),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            label,
            style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 12),
          ),
          const SizedBox(height: 2),
          Text(value.trim().isEmpty ? '—' : value),
        ],
      ),
    );
  }

  List<Widget> _editableChildren(BuildContext context, ThemeData theme) {
    return [
      const Align(
        alignment: Alignment.centerLeft,
        child: Text('Tidsram', style: TextStyle(fontWeight: FontWeight.w700)),
      ),
      const SizedBox(height: 8),
      Row(
        children: [
          Expanded(
            child: OutlinedButton.icon(
              key: const ValueKey('campaign_starts_at'),
              onPressed: () => _pickDate(context, isStart: true),
              icon: const Icon(Icons.event_outlined, size: 18),
              label: Text('Start: ${formatCampaignDate(controller.startsAt)}'),
            ),
          ),
          const SizedBox(width: 8),
          Expanded(
            child: OutlinedButton.icon(
              key: const ValueKey('campaign_ends_at'),
              onPressed: () => _pickDate(context, isStart: false),
              icon: const Icon(Icons.event_busy_outlined, size: 18),
              label: Text('Slut: ${formatCampaignDate(controller.endsAt)}'),
            ),
          ),
        ],
      ),
      const SizedBox(height: 8),
      Text(
        'När kampanjen tar slut arkiveras erbjudandet automatiskt. '
        'Familjen visar då Aveli:s ordinarie erbjudande igen.',
        style: theme.textTheme.bodySmall,
      ),
      const SizedBox(height: 20),
      const Align(
        alignment: Alignment.centerLeft,
        child: Text('Målgrupp', style: TextStyle(fontWeight: FontWeight.w700)),
      ),
      const SizedBox(height: 8),
      DropdownButton<CampaignAudienceKind>(
        key: const ValueKey('campaign_audience_kind'),
        value: controller.audienceKind,
        isExpanded: true,
        items: [
          for (final kind in CampaignAudienceKind.values)
            DropdownMenuItem<CampaignAudienceKind>(
              value: kind,
              child: Text(kind.label),
            ),
        ],
        onChanged: (selection) {
          if (selection == null) return;
          controller.audienceKind = selection;
          onChanged();
        },
      ),
      const SizedBox(height: 8),
      Text(
        'Du får se hur många som nås innan brevet skickas. '
        'Den som redan har alla kurser i paketet får inget erbjudande. '
        'Den som har en del av paketet kan få det. '
        'Vi respekterar elevernas val att avstå från erbjudandemejl.',
        style: theme.textTheme.bodySmall,
      ),
      if (controller.usesOccurrenceContent) ...[
        const SizedBox(height: 16),
        Align(
          alignment: Alignment.centerLeft,
          child: OutlinedButton.icon(
            key: const ValueKey('campaign_generate'),
            onPressed: generationInFlight || occurrenceBusy
                ? null
                : () => onGenerate?.call(),
            icon: generationInFlight
                ? const SizedBox(
                    width: 16,
                    height: 16,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                : const Icon(Icons.auto_awesome_outlined, size: 18),
            label: Text(
              generationInFlight ? 'Kampanjen genereras…' : 'Generera kampanj',
            ),
          ),
        ),
        if (generationMessage != null) ...[
          const SizedBox(height: 6),
          Text(
            generationMessage!,
            key: const ValueKey('campaign_generation_message'),
            style: theme.textTheme.bodySmall,
          ),
        ],
        const SizedBox(height: 20),
        Row(
          children: [
            const Expanded(
              child: Text(
                'Utskicksdagar',
                style: TextStyle(fontWeight: FontWeight.w700),
              ),
            ),
            Text(
              '${controller.occurrences.length} av 365',
              style: theme.textTheme.bodySmall,
            ),
          ],
        ),
        const SizedBox(height: 4),
        Text(
          'Datum och tid gäller i Stockholm. Du kan välja högst ett utskick '
          'per kalenderdag.',
          style: theme.textTheme.bodySmall,
        ),
        const SizedBox(height: 8),
        Align(
          alignment: Alignment.centerLeft,
          child: OutlinedButton.icon(
            key: const ValueKey('campaign_add_occurrence'),
            onPressed: occurrenceBusy || controller.occurrences.length >= 365
                ? null
                : () => _addOccurrence(context),
            icon: const Icon(Icons.add, size: 18),
            label: const Text('Lägg till utskicksdag'),
          ),
        ),
        if (controller.occurrences.isEmpty) ...[
          const SizedBox(height: 8),
          const Align(
            alignment: Alignment.centerLeft,
            child: Text('Inga utskicksdagar är valda ännu.'),
          ),
        ] else ...[
          const SizedBox(height: 10),
          Wrap(
            key: const ValueKey('campaign_occurrence_navigation'),
            spacing: 8,
            runSpacing: 8,
            children: [
              for (final occurrence in controller.occurrences)
                InputChip(
                  key: ValueKey('campaign_occurrence_${occurrence.id}'),
                  selected:
                      controller.selectedLetter?.occurrenceId == occurrence.id,
                  onPressed: occurrenceBusy || occurrence.id == null
                      ? null
                      : () => onSelectOccurrence?.call(occurrence.id!),
                  onDeleted: occurrenceBusy
                      ? null
                      : () => _removeOccurrence(occurrence),
                  deleteIcon: const Icon(Icons.close, size: 16),
                  label: Text(
                    (controller
                                .copyIssuesByOccurrence[occurrence.id]
                                ?.isNotEmpty ??
                            false)
                        ? '${formatStockholmOccurrence(occurrence)} · Text att rätta'
                        : formatStockholmOccurrence(occurrence),
                  ),
                ),
            ],
          ),
        ],
      ],
      const SizedBox(height: 20),
      Align(
        alignment: Alignment.centerLeft,
        child: Wrap(
          crossAxisAlignment: WrapCrossAlignment.center,
          spacing: 12,
          runSpacing: 2,
          children: [
            const Text('Brev', style: TextStyle(fontWeight: FontWeight.w700)),
            if (controller.usesOccurrenceContent &&
                controller.selectedOccurrence != null)
              Text(
                formatStockholmOccurrence(controller.selectedOccurrence!),
                key: const ValueKey('campaign_selected_occurrence_time'),
                style: theme.textTheme.bodyMedium?.copyWith(
                  fontWeight: FontWeight.w600,
                ),
              ),
          ],
        ),
      ),
      const SizedBox(height: 8),
      if (controller.usesOccurrenceContent &&
          controller.selectedLetter == null) ...[
        Text(
          controller.occurrences.isEmpty
              ? 'Lägg till en utskicksdag för att skriva dess brev.'
              : 'Välj en utskicksdag för att skriva dess brev.',
          key: const ValueKey('campaign_no_selected_occurrence'),
          style: theme.textTheme.bodySmall,
        ),
      ] else ...[
        if (controller.copyIssuesByOccurrence[controller
                .selectedLetter
                ?.occurrenceId]
            case final issues? when issues.isNotEmpty) ...[
          Text(
            'Rätta uppgifterna i brevet och spara det igen.',
            style: theme.textTheme.titleSmall,
          ),
          for (final issue in issues)
            Text(
              describeCampaignCopyIssue(issue),
              style: TextStyle(color: theme.colorScheme.error),
            ),
          const SizedBox(height: 8),
        ],
        TextField(
          key: const ValueKey('campaign_subject'),
          controller: controller.subject,
          maxLength: 160,
          onChanged: (_) {
            controller.markOccurrenceLetterDirty();
            onChanged();
          },
          decoration: const InputDecoration(labelText: 'Ämnesrad'),
        ),
        if (!controller.usesOccurrenceContent)
          TextField(
            key: const ValueKey('campaign_title'),
            controller: controller.title,
            maxLength: 120,
            decoration: const InputDecoration(labelText: 'Rubrik i brevet'),
          ),
        TextField(
          key: const ValueKey('campaign_heading'),
          controller: controller.heading,
          maxLength: 120,
          onChanged: (_) {
            controller.markOccurrenceLetterDirty();
            onChanged();
          },
          decoration: const InputDecoration(labelText: 'Rubrik'),
        ),
        TextField(
          key: const ValueKey('campaign_body'),
          controller: controller.body,
          minLines: 4,
          maxLines: 10,
          maxLength: 4000,
          onChanged: (_) {
            controller.markOccurrenceLetterDirty();
            onChanged();
          },
          decoration: const InputDecoration(
            labelText: 'Brödtext',
            helperText:
                'Länkar som börjar med http:// eller https:// blir '
                'klickbara. Övrig text visas som text.',
            helperMaxLines: 2,
          ),
        ),
        TextField(
          key: const ValueKey('campaign_paragraph_secondary'),
          controller: controller.paragraphSecondary,
          maxLength: 400,
          onChanged: (_) {
            controller.markOccurrenceLetterDirty();
            onChanged();
          },
          decoration: const InputDecoration(labelText: 'Avslutande mening'),
        ),
        TextField(
          key: const ValueKey('campaign_cta_label'),
          controller: controller.ctaLabel,
          maxLength: 40,
          onChanged: (_) {
            controller.markOccurrenceLetterDirty();
            onChanged();
          },
          decoration: const InputDecoration(labelText: 'Text på knappen'),
        ),
        const SizedBox(height: 8),
        Text(
          'Brevet kommer från Aveli och avslutas med Aveli:s hälsning och '
          'en länk till mottagarens notisinställningar. Avsändare, fot och '
          'logotyp går inte att ändra.',
          style: theme.textTheme.bodySmall,
        ),
        if (controller.usesOccurrenceContent) ...[
          const SizedBox(height: 6),
          Text(
            switch (controller.selectedLetter?.provenance) {
              'generated' => 'Genererat',
              'generated_then_edited' => 'Genererat och redigerat',
              _ => 'Manuellt',
            },
            key: const ValueKey('campaign_occurrence_provenance'),
            style: theme.textTheme.labelSmall,
          ),
        ],
      ],
      if (onPreview != null &&
          (!controller.usesOccurrenceContent ||
              controller.selectedLetter != null)) ...[
        const SizedBox(height: 16),
        const Divider(),
        const SizedBox(height: 8),
        const Text(
          'Prova brevet först',
          style: TextStyle(fontWeight: FontWeight.w700),
        ),
        const SizedBox(height: 4),
        Text(
          'Skickar brevet till din egen adress, precis som mottagarna '
          'kommer att se det. Ingen mottagare får det, kampanjen förblir '
          'oskickad och du stannar kvar här.',
          style: theme.textTheme.bodySmall,
        ),
        if (controller.usesOccurrenceContent) ...[
          const SizedBox(height: 6),
          Text(
            controller.previewCurrent
                ? 'Det valda brevet har ett aktuellt prov.'
                : 'Det valda brevet saknar ett aktuellt prov. Kampanjen behöver minst ett prov för att kunna starta.',
            key: const ValueKey('campaign_occurrence_preview_status'),
            style: theme.textTheme.bodySmall?.copyWith(
              fontWeight: FontWeight.w700,
            ),
          ),
        ],
        const SizedBox(height: 8),
        Align(alignment: Alignment.centerLeft, child: _previewAction()),
        if (previewSentTo != null) ...[
          const SizedBox(height: 6),
          Text(
            'Provet skickades till $previewSentTo.',
            key: const ValueKey('campaign_preview_sent'),
            style: theme.textTheme.bodySmall,
          ),
        ],
        if (previewError != null) ...[
          const SizedBox(height: 6),
          Text(
            previewError!,
            key: const ValueKey('campaign_preview_error'),
            style: theme.textTheme.bodySmall?.copyWith(
              color: theme.colorScheme.error,
            ),
          ),
        ],
      ],
      if (mode == CampaignPanelMode.draft && onDiscard != null) ...[
        const SizedBox(height: 16),
        const Divider(),
        const SizedBox(height: 8),
        const Text(
          'Kasta utkastet',
          style: TextStyle(fontWeight: FontWeight.w700),
        ),
        const SizedBox(height: 4),
        Text(
          'Kampanjen tas inte bort. Den behålls som kastad historik och '
          'erbjudandet blir tillgängligt för en ny kampanj.',
          style: theme.textTheme.bodySmall,
        ),
        const SizedBox(height: 8),
        Align(
          alignment: Alignment.centerLeft,
          child: TextButton.icon(
            key: const ValueKey('campaign_discard_draft'),
            onPressed: discardInFlight || previewInFlight
                ? null
                : () => onDiscard!(),
            style: TextButton.styleFrom(
              foregroundColor: theme.colorScheme.error,
            ),
            icon: discardInFlight
                ? const SizedBox(
                    width: 16,
                    height: 16,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                : const Icon(Icons.cancel_outlined, size: 18),
            label: Text(
              discardInFlight ? 'Kastar utkastet…' : 'Kasta utkastet',
            ),
          ),
        ),
      ],
    ];
  }

  Widget _previewAction() {
    final onPressed = previewInFlight || discardInFlight
        ? null
        : () => onPreview!();
    final icon = previewInFlight
        ? const SizedBox(
            width: 16,
            height: 16,
            child: CircularProgressIndicator(strokeWidth: 2),
          )
        : const Icon(Icons.outgoing_mail, size: 18);
    final label = Text(
      controller.usesOccurrenceContent
          ? 'Spara brevet och skicka prov till mig själv'
          : mode == CampaignPanelMode.none
          ? 'Spara utkast och skicka prov till mig själv'
          : 'Spara ändringarna och skicka prov till mig själv',
    );
    if (controller.usesOccurrenceContent && controller.previewCurrent) {
      return OutlinedButton.icon(
        key: const ValueKey('campaign_preview_send'),
        onPressed: onPressed,
        icon: icon,
        label: label,
      );
    }
    return FilledButton.icon(
      key: const ValueKey('campaign_preview_send'),
      onPressed: onPressed,
      icon: icon,
      label: label,
    );
  }
}

class OccurrenceCampaignStartButton extends StatelessWidget {
  const OccurrenceCampaignStartButton({
    super.key,
    required this.previewCurrent,
    required this.busy,
    required this.onPressed,
  });

  final bool previewCurrent;
  final bool busy;
  final VoidCallback? onPressed;

  @override
  Widget build(BuildContext context) {
    final action = busy ? null : onPressed;
    final icon = busy
        ? const SizedBox(
            width: 18,
            height: 18,
            child: CircularProgressIndicator(strokeWidth: 2),
          )
        : const Icon(Icons.play_arrow_outlined);
    final label = Text(busy ? 'Startar kampanjen...' : 'Starta kampanjen');
    if (previewCurrent) {
      return FilledButton.icon(
        key: const ValueKey('campaign_start'),
        onPressed: action,
        icon: icon,
        label: label,
      );
    }
    return OutlinedButton.icon(
      key: const ValueKey('campaign_start'),
      onPressed: action,
      icon: icon,
      label: label,
    );
  }
}

class CancelledCampaignHistoryCard extends StatelessWidget {
  const CancelledCampaignHistoryCard({
    super.key,
    required this.campaign,
    required this.schedule,
    this.loading = false,
  });

  final OfferCampaign campaign;
  final CampaignSchedule? schedule;
  final bool loading;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final occurrences = schedule?.items ?? const <CampaignOccurrence>[];
    final completed = occurrences
        .where((item) => item.lifecycleStatus == 'completed')
        .length;
    final missed = occurrences
        .where((item) => item.lifecycleStatus == 'missed')
        .length;
    final stopped = occurrences
        .where((item) => item.lifecycleStatus == 'cancelled')
        .length;
    final sentLetters = occurrences.fold<int>(
      0,
      (total, item) => total + item.sentCount,
    );
    final failedLetters = occurrences.fold<int>(
      0,
      (total, item) => total + item.failedCount,
    );
    final stoppedLetters = occurrences.fold<int>(
      0,
      (total, item) => total + item.stoppedCount,
    );

    return Card(
      key: const ValueKey('campaign_cancelled_history'),
      margin: EdgeInsets.zero,
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(
                  Icons.history_outlined,
                  size: 18,
                  color: theme.colorScheme.outline,
                ),
                const SizedBox(width: 8),
                const Expanded(
                  child: Text(
                    'Senast avbrutna kampanj',
                    style: TextStyle(fontWeight: FontWeight.w700),
                  ),
                ),
                const Chip(label: Text('Avbruten')),
              ],
            ),
            const SizedBox(height: 8),
            Text(
              'Kampanjen avbröts ${formatCampaignDate(campaign.cancelledAt)}. '
              'Den finns kvar som historik och erbjudandet är tillgängligt '
              'för en ny kampanj.',
              key: const ValueKey('campaign_cancelled_retention_copy'),
            ),
            const SizedBox(height: 10),
            if (loading)
              const LinearProgressIndicator(
                key: ValueKey('campaign_cancelled_history_loading'),
              )
            else if (schedule == null)
              Text(
                'Resultatet kunde inte hämtas just nu.',
                style: theme.textTheme.bodySmall,
              )
            else ...[
              Text(
                '$completed utskick genomfördes, $missed missades och '
                '$stopped stoppades.',
                key: const ValueKey('campaign_cancelled_occurrence_counts'),
              ),
              const SizedBox(height: 4),
              Text(
                '$sentLetters skickade, $failedLetters misslyckades och '
                '$stoppedLetters stoppades.',
                key: const ValueKey('campaign_cancelled_delivery_counts'),
              ),
              const SizedBox(height: 4),
              Text(
                'Skickade betyder godkända av e-postleverantören, inte '
                'bevisat öppnade brev.',
                style: theme.textTheme.bodySmall,
              ),
            ],
          ],
        ),
      ),
    );
  }
}

class _CampaignModeChip extends StatelessWidget {
  const _CampaignModeChip({required this.mode});

  final CampaignPanelMode mode;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final (label, background, foreground) = switch (mode) {
      CampaignPanelMode.draft => (
        'Utkast',
        scheme.tertiaryContainer,
        scheme.onTertiaryContainer,
      ),
      CampaignPanelMode.running => (
        'Pågår',
        scheme.primaryContainer,
        scheme.onPrimaryContainer,
      ),
      CampaignPanelMode.sent => (
        'Skickad',
        scheme.primaryContainer,
        scheme.onPrimaryContainer,
      ),
      CampaignPanelMode.elapsed => (
        'Avslutad',
        scheme.surfaceContainerHighest,
        scheme.onSurfaceVariant,
      ),
      _ => ('', scheme.surface, scheme.onSurface),
    };
    if (label.isEmpty) return const SizedBox.shrink();
    return Container(
      key: ValueKey('campaign_mode_chip_${mode.name}'),
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
      decoration: BoxDecoration(
        color: background,
        borderRadius: BorderRadius.circular(999),
      ),
      child: Text(
        label,
        style: TextStyle(
          fontSize: 11,
          fontWeight: FontWeight.w700,
          color: foreground,
        ),
      ),
    );
  }
}

Future<bool> showOccurrenceCampaignStartDialog(
  BuildContext context, {
  required int currentPreviewCount,
  required int totalLetterCount,
}) async {
  final result = await showDialog<bool>(
    context: context,
    builder: (dialogContext) => AlertDialog(
      title: const Text('Starta kampanjen?'),
      content: SizedBox(
        width: 460,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              'När du startar låses utskicksdagarna, målgruppen och alla '
              'brev. Kampanjen skickar automatiskt varje brev vid den valda '
              'Stockholmstiden.',
            ),
            const SizedBox(height: 12),
            Text(
              '$currentPreviewCount av $totalLetterCount brev har aktuella '
              'prov. ${currentPreviewCount == 0 ? campaignPreviewRequiredMessage : 'Det räcker med ett aktuellt prov.'}',
              key: const ValueKey('campaign_start_preview_count'),
            ),
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.of(dialogContext).pop(false),
          child: Text(
            currentPreviewCount == 0 ? 'Tillbaka till brevet' : 'Inte nu',
          ),
        ),
        FilledButton(
          key: const ValueKey('campaign_start_confirm'),
          onPressed: currentPreviewCount == 0
              ? null
              : () => Navigator.of(dialogContext).pop(true),
          child: const Text('Starta kampanjen'),
        ),
      ],
    ),
  );
  return result ?? false;
}

Future<bool> showActiveCampaignCancelDialog(BuildContext context) async {
  final result = await showDialog<bool>(
    context: context,
    builder: (dialogContext) => AlertDialog(
      title: const Text('Avbryt kampanjen?'),
      content: const Text(
        'Brev som redan har godkänts av e-postleverantören kan inte tas '
        'tillbaka. Framtida brev stoppas. Kampanjen behålls som avbruten '
        'historik och erbjudandet blir tillgängligt för en ny kampanj.',
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.of(dialogContext).pop(false),
          child: const Text('Fortsätt kampanjen'),
        ),
        FilledButton(
          key: const ValueKey('campaign_cancel_confirm'),
          onPressed: () => Navigator.of(dialogContext).pop(true),
          child: const Text('Avbryt kampanjen'),
        ),
      ],
    ),
  );
  return result ?? false;
}

Future<bool> showCampaignReviewDialog(
  BuildContext context, {
  required OfferCampaign campaign,
  Future<CampaignPreviewResult> Function()? onPreview,
  String Function(Object error)? previewErrorMessage,
  ImageProvider? heroImage,
}) async {
  String? previewSentTo;
  String? previewError;
  var previewInFlight = false;
  var previewCurrent = campaign.previewCurrent;
  final confirmed = await showDialog<bool>(
    context: context,
    builder: (dialogContext) {
      return StatefulBuilder(
        builder: (dialogContext, setDialogState) {
          final audience = campaign.audience;
          final letter = campaign.letter;
          return AlertDialog(
            title: const Text('Skicka kampanjen?'),
            content: SizedBox(
              width: 460,
              child: SingleChildScrollView(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'Det här går ut',
                      style: Theme.of(dialogContext).textTheme.titleSmall
                          ?.copyWith(fontWeight: FontWeight.w700),
                    ),
                    const SizedBox(height: 8),
                    Container(
                      key: const ValueKey('campaign_review_letter'),
                      width: double.infinity,
                      padding: const EdgeInsets.all(12),
                      decoration: BoxDecoration(
                        color: Theme.of(
                          dialogContext,
                        ).colorScheme.surfaceContainerHighest,
                        borderRadius: BorderRadius.circular(8),
                      ),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            'Ämnesrad: ${letter.subject}',
                            style: const TextStyle(fontWeight: FontWeight.w700),
                          ),
                          const SizedBox(height: 10),
                          if (heroImage != null) ...[
                            ClipRRect(
                              key: const ValueKey('campaign_review_hero_image'),
                              borderRadius: BorderRadius.circular(8),
                              child: Image(
                                image: heroImage,
                                fit: BoxFit.fitWidth,
                                width: double.infinity,
                                errorBuilder: (context, _, _) => SizedBox(
                                  height: 120,
                                  child: ColoredBox(
                                    color: Theme.of(
                                      context,
                                    ).colorScheme.surfaceContainerHighest,
                                    child: Center(
                                      child: Padding(
                                        padding: const EdgeInsets.all(12),
                                        child: Text(
                                          'Erbjudandets bild kunde inte visas '
                                          'här. Skicka ett prov till dig '
                                          'själv för att se brevet som '
                                          'mottagaren får det.',
                                          textAlign: TextAlign.center,
                                          style: Theme.of(
                                            context,
                                          ).textTheme.bodySmall,
                                        ),
                                      ),
                                    ),
                                  ),
                                ),
                              ),
                            ),
                            const SizedBox(height: 12),
                          ],
                          Text(
                            letter.title,
                            style: const TextStyle(fontWeight: FontWeight.w700),
                          ),
                          const SizedBox(height: 6),
                          Text(letter.heading),
                          const SizedBox(height: 6),
                          Text(letter.body),
                          const SizedBox(height: 6),
                          Text(letter.paragraphSecondary),
                          const SizedBox(height: 10),
                          Align(
                            alignment: Alignment.centerLeft,
                            child: Container(
                              padding: const EdgeInsets.symmetric(
                                horizontal: 14,
                                vertical: 8,
                              ),
                              decoration: BoxDecoration(
                                color: Theme.of(
                                  dialogContext,
                                ).colorScheme.primary,
                                borderRadius: BorderRadius.circular(6),
                              ),
                              child: Text(
                                letter.ctaLabel,
                                style: TextStyle(
                                  color: Theme.of(
                                    dialogContext,
                                  ).colorScheme.onPrimary,
                                  fontWeight: FontWeight.w700,
                                ),
                              ),
                            ),
                          ),
                        ],
                      ),
                    ),
                    const SizedBox(height: 8),
                    Text(
                      heroImage != null
                          ? 'Bilden följer med i mailet. Avsändare, fot och '
                                'logotyp läggs till av Aveli.'
                          : 'Avsändare, fot och logotyp läggs till av Aveli.',
                      style: Theme.of(dialogContext).textTheme.bodySmall,
                    ),
                    const Divider(height: 24),
                    Text('Målgrupp: ${campaign.audienceKind.label}'),
                    const SizedBox(height: 12),
                    Text(
                      '${audience.reachable} av ${audience.total} får brevet',
                      style: const TextStyle(fontWeight: FontWeight.w700),
                    ),
                    if (audience.suppressedOwnership > 0) ...[
                      const SizedBox(height: 4),
                      Text(
                        '${audience.suppressedOwnership} undantas på grund av kursägande och '
                        'får inget brev.',
                      ),
                    ],
                    if (audience.withoutEmail > 0) ...[
                      const SizedBox(height: 4),
                      Text('${audience.withoutEmail} saknar e-postadress.'),
                    ],
                    const SizedBox(height: 12),
                    Text(
                      'Kampanjen gäller till '
                      '${formatCampaignDate(campaign.endsAt)}. Då arkiveras '
                      'erbjudandet automatiskt.',
                    ),
                    if (!previewCurrent && onPreview != null)
                      const Padding(
                        padding: EdgeInsets.only(top: 12),
                        child: Text(
                          'Välj Prova på mig själv. När provet har skickats kan du skicka brevet till mottagarna.',
                        ),
                      ),
                    if (previewSentTo != null) ...[
                      const SizedBox(height: 12),
                      Text(
                        'Ett prov skickades till $previewSentTo. Ingen medlem '
                        'fick det. Brevet är nu provat i sin aktuella version.',
                        key: const ValueKey('campaign_review_preview_sent'),
                        style: Theme.of(dialogContext).textTheme.bodySmall,
                      ),
                    ],
                    if (previewError != null) ...[
                      const SizedBox(height: 12),
                      Text(
                        previewError!,
                        key: const ValueKey('campaign_review_preview_error'),
                        style: Theme.of(dialogContext).textTheme.bodySmall
                            ?.copyWith(
                              color: Theme.of(dialogContext).colorScheme.error,
                            ),
                      ),
                    ],
                  ],
                ),
              ),
            ),
            actions: [
              if (onPreview != null)
                (previewCurrent
                    ? OutlinedButton.icon(
                        key: const ValueKey('campaign_review_preview'),
                        onPressed: previewInFlight
                            ? null
                            : () async {
                                setDialogState(() {
                                  previewInFlight = true;
                                  previewError = null;
                                });
                                try {
                                  final result = await onPreview();
                                  setDialogState(() {
                                    previewInFlight = false;
                                    previewSentTo =
                                        result.sentTo ?? 'din adress';
                                    previewCurrent =
                                        result.campaign?.previewCurrent ??
                                        false;
                                  });
                                } catch (error) {
                                  setDialogState(() {
                                    previewInFlight = false;
                                    previewError =
                                        previewErrorMessage?.call(error) ??
                                        campaignPreviewErrorMessage(
                                          null,
                                          draftWasSaved: true,
                                        );
                                  });
                                }
                              },
                        icon: previewInFlight
                            ? const SizedBox(
                                width: 14,
                                height: 14,
                                child: CircularProgressIndicator(
                                  strokeWidth: 2,
                                ),
                              )
                            : const Icon(Icons.outgoing_mail, size: 18),
                        label: const Text('Prova på mig själv'),
                      )
                    : FilledButton.icon(
                        key: const ValueKey('campaign_review_preview'),
                        onPressed: previewInFlight
                            ? null
                            : () async {
                                setDialogState(() {
                                  previewInFlight = true;
                                  previewError = null;
                                });
                                try {
                                  final result = await onPreview();
                                  setDialogState(() {
                                    previewInFlight = false;
                                    previewSentTo =
                                        result.sentTo ?? 'din adress';
                                    previewCurrent =
                                        result.campaign?.previewCurrent ??
                                        false;
                                  });
                                } catch (error) {
                                  setDialogState(() {
                                    previewInFlight = false;
                                    previewError =
                                        previewErrorMessage?.call(error) ??
                                        campaignPreviewErrorMessage(
                                          null,
                                          draftWasSaved: true,
                                        );
                                  });
                                }
                              },
                        icon: previewInFlight
                            ? const SizedBox(
                                width: 14,
                                height: 14,
                                child: CircularProgressIndicator(
                                  strokeWidth: 2,
                                ),
                              )
                            : const Icon(Icons.outgoing_mail, size: 18),
                        label: const Text('Prova på mig själv'),
                      )),
              TextButton(
                onPressed: () => Navigator.of(dialogContext).pop(false),
                child: const Text('Inte nu'),
              ),
              FilledButton(
                key: const ValueKey('campaign_send_confirm'),
                onPressed: previewCurrent && !previewInFlight
                    ? () => Navigator.of(dialogContext).pop(true)
                    : null,
                child: const Text('Skicka till mottagarna'),
              ),
            ],
          );
        },
      );
    },
  );
  return confirmed ?? false;
}
