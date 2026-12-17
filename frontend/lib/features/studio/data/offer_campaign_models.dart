library;

enum CampaignAudienceKind {
  allActiveLearners('all_active_learners', 'Alla aktiva elever'),
  allMembers('all_members', 'Alla medlemmar'),
  ownLearners('own_learners', 'Mina elever');

  const CampaignAudienceKind(this.wireValue, this.label);

  final String wireValue;
  final String label;

  static CampaignAudienceKind fromWire(String? value) {
    for (final kind in CampaignAudienceKind.values) {
      if (kind.wireValue == value) return kind;
    }
    return CampaignAudienceKind.allMembers;
  }
}

class CampaignLetterDraft {
  const CampaignLetterDraft({
    required this.subject,
    required this.title,
    required this.heading,
    required this.body,
    required this.paragraphSecondary,
    required this.ctaLabel,
  });

  final String subject;
  final String title;
  final String heading;
  final String body;
  final String paragraphSecondary;
  final String ctaLabel;

  Map<String, Object?> toJson() => <String, Object?>{
    'subject': subject,
    'title': title,
    'heading': heading,
    'body': body,
    'paragraph_secondary': paragraphSecondary,
    'cta_label': ctaLabel,
  };

  Map<String, Object?> toOccurrenceJson() => <String, Object?>{
    'subject': subject,
    'heading': heading,
    'body': body,
    'paragraph_secondary': paragraphSecondary,
    'cta_label': ctaLabel,
  };

  static CampaignLetterDraft fromJson(Map<String, Object?> json) {
    String read(String key) => (json[key] as String?)?.trim() ?? '';
    return CampaignLetterDraft(
      subject: read('subject'),
      title: read('title'),
      heading: read('heading'),
      body: read('body'),
      paragraphSecondary: read('paragraph_secondary'),
      ctaLabel: read('cta_label'),
    );
  }
}

class CampaignAudienceSummary {
  const CampaignAudienceSummary({
    required this.total,
    required this.suppressedOwnership,
    required this.reachable,
    required this.withoutEmail,
  });

  final int total;
  final int suppressedOwnership;
  final int reachable;
  final int withoutEmail;

  static const CampaignAudienceSummary empty = CampaignAudienceSummary(
    total: 0,
    suppressedOwnership: 0,
    reachable: 0,
    withoutEmail: 0,
  );

  static CampaignAudienceSummary fromJson(Map<String, Object?>? json) {
    if (json == null) return empty;
    int read(String key) {
      final value = json[key];
      if (value is int) return value;
      if (value is num) return value.toInt();
      return 0;
    }

    return CampaignAudienceSummary(
      total: read('total'),
      suppressedOwnership: read('suppressed_ownership'),
      reachable: read('reachable'),
      withoutEmail: read('without_email'),
    );
  }

  String get summaryLine {
    final buffer = StringBuffer('$reachable av $total får brevet');
    if (suppressedOwnership > 0) {
      buffer.write('. $suppressedOwnership undantas på grund av kursägande');
    }
    if (withoutEmail > 0) {
      buffer.write('. $withoutEmail saknar e-postadress');
    }
    return '$buffer.';
  }
}

class OfferCampaign {
  const OfferCampaign({
    required this.id,
    required this.specialOfferId,
    required this.startsAt,
    required this.endsAt,
    required this.audienceKind,
    required this.lifecycleStatus,
    required this.letter,
    required this.audience,
    this.dispatchedAt,
    this.elapsedAt,
    this.cancelledAt,
    this.previewSentAt,
    this.contentUpdatedAt,
    this.previewCurrent = false,
    this.contentSourceKind = 'legacy_campaign',
    this.occurrenceScheduleRevision = 0,
    this.occurrenceScheduleHash,
  });

  final String id;
  final String specialOfferId;
  final DateTime startsAt;
  final DateTime endsAt;
  final CampaignAudienceKind audienceKind;
  final String lifecycleStatus;
  final CampaignLetterDraft letter;
  final CampaignAudienceSummary audience;
  final DateTime? dispatchedAt;
  final DateTime? elapsedAt;
  final DateTime? cancelledAt;
  final DateTime? previewSentAt;
  final DateTime? contentUpdatedAt;

  final bool previewCurrent;
  final String contentSourceKind;
  final int occurrenceScheduleRevision;
  final String? occurrenceScheduleHash;

  bool get usesOccurrenceContent => contentSourceKind == 'occurrence';

  bool get isDraft => lifecycleStatus == 'draft';
  bool get isSent => lifecycleStatus == 'sent';
  bool get isCancelled => lifecycleStatus == 'cancelled';

  static DateTime? _date(Object? value) {
    if (value is String && value.trim().isNotEmpty) {
      return DateTime.tryParse(value)?.toLocal();
    }
    return null;
  }

  static OfferCampaign? fromJson(Object? raw) {
    if (raw is! Map) return null;
    final json = raw.cast<String, Object?>();
    final id = (json['id'] as String?)?.trim();
    final offerId = (json['special_offer_id'] as String?)?.trim();
    final startsAt = _date(json['starts_at']);
    final endsAt = _date(json['ends_at']);
    if (id == null || id.isEmpty || offerId == null || offerId.isEmpty) {
      return null;
    }
    if (startsAt == null || endsAt == null) return null;
    final letterJson = json['letter'];
    return OfferCampaign(
      id: id,
      specialOfferId: offerId,
      startsAt: startsAt,
      endsAt: endsAt,
      audienceKind: CampaignAudienceKind.fromWire(
        json['audience_kind'] as String?,
      ),
      lifecycleStatus: (json['lifecycle_status'] as String?)?.trim() ?? 'draft',
      letter: letterJson is Map
          ? CampaignLetterDraft.fromJson(letterJson.cast<String, Object?>())
          : const CampaignLetterDraft(
              subject: '',
              title: '',
              heading: '',
              body: '',
              paragraphSecondary: '',
              ctaLabel: '',
            ),
      audience: CampaignAudienceSummary.fromJson(
        (json['audience'] as Map?)?.cast<String, Object?>(),
      ),
      dispatchedAt: _date(json['dispatched_at']),
      elapsedAt: _date(json['elapsed_at']),
      cancelledAt: _date(json['cancelled_at']),
      previewSentAt: _date(json['preview_sent_at']),
      contentUpdatedAt: _date(json['content_updated_at']),
      previewCurrent: json['preview_current'] == true,
      contentSourceKind:
          (json['content_source_kind'] as String?)?.trim() ?? 'legacy_campaign',
      occurrenceScheduleRevision:
          (json['occurrence_schedule_revision'] as num?)?.toInt() ?? 0,
      occurrenceScheduleHash: (json['occurrence_schedule_hash'] as String?)
          ?.trim(),
    );
  }
}

class CampaignOccurrence {
  const CampaignOccurrence({
    required this.id,
    required this.ordinal,
    required this.localDate,
    required this.hour,
    required this.minute,
    required this.lifecycleStatus,
    this.dueAt,
    this.sendUntilAt,
    this.eligibleCount = 0,
    this.sentCount = 0,
    this.failedCount = 0,
    this.stoppedCount = 0,
  });

  final String? id;
  final int ordinal;
  final DateTime localDate;
  final int hour;
  final int minute;
  final String lifecycleStatus;
  final DateTime? dueAt;
  final DateTime? sendUntilAt;
  final int eligibleCount;
  final int sentCount;
  final int failedCount;
  final int stoppedCount;

  String get localDateWire {
    final month = localDate.month.toString().padLeft(2, '0');
    final day = localDate.day.toString().padLeft(2, '0');
    return '${localDate.year}-$month-$day';
  }

  String get localTimeWire =>
      '${hour.toString().padLeft(2, '0')}:${minute.toString().padLeft(2, '0')}:00';

  Map<String, Object?> toJson() => <String, Object?>{
    if (id != null) 'id': id,
    'local_date': localDateWire,
    'local_time': localTimeWire,
  };

  static CampaignOccurrence? fromJson(Object? raw) {
    if (raw is! Map) return null;
    final json = raw.cast<String, Object?>();
    final id = (json['id'] as String?)?.trim();
    final dateText = (json['local_date'] as String?)?.trim();
    final timeText = (json['local_time'] as String?)?.trim();
    final localDate = dateText == null ? null : DateTime.tryParse(dateText);
    final timeParts = timeText?.split(':') ?? const <String>[];
    final hour = timeParts.isEmpty ? null : int.tryParse(timeParts[0]);
    final minute = timeParts.length < 2 ? null : int.tryParse(timeParts[1]);
    if (id == null ||
        id.isEmpty ||
        localDate == null ||
        hour == null ||
        minute == null) {
      return null;
    }
    return CampaignOccurrence(
      id: id,
      ordinal: (json['ordinal'] as num?)?.toInt() ?? 0,
      localDate: DateTime(localDate.year, localDate.month, localDate.day),
      hour: hour,
      minute: minute,
      lifecycleStatus:
          (json['lifecycle_status'] as String?)?.trim() ?? 'planned',
      dueAt: OfferCampaign._date(json['due_at']),
      sendUntilAt: OfferCampaign._date(json['send_until_at']),
      eligibleCount: (json['eligible_count'] as num?)?.toInt() ?? 0,
      sentCount: (json['sent_count'] as num?)?.toInt() ?? 0,
      failedCount: (json['failed_count'] as num?)?.toInt() ?? 0,
      stoppedCount: (json['stopped_count'] as num?)?.toInt() ?? 0,
    );
  }
}

class CampaignSchedule {
  const CampaignSchedule({
    required this.campaignId,
    required this.revision,
    required this.scheduleHash,
    required this.items,
  });

  final String campaignId;
  final int revision;
  final String? scheduleHash;
  final List<CampaignOccurrence> items;

  static CampaignSchedule fromJson(Object? raw) {
    final json = raw is Map ? raw.cast<String, Object?>() : <String, Object?>{};
    final rawItems = json['items'];
    return CampaignSchedule(
      campaignId: (json['campaign_id'] as String?)?.trim() ?? '',
      revision: (json['revision'] as num?)?.toInt() ?? 0,
      scheduleHash: (json['schedule_hash'] as String?)?.trim(),
      items: rawItems is List
          ? rawItems
                .map(CampaignOccurrence.fromJson)
                .whereType<CampaignOccurrence>()
                .toList(growable: false)
          : const <CampaignOccurrence>[],
    );
  }
}

class CampaignCopyIssue {
  const CampaignCopyIssue(
    this.field,
    this.phrase,
    this.message,
    this.occurrenceId,
  );

  final String field;
  final String phrase;
  final String message;
  final String? occurrenceId;

  static List<CampaignCopyIssue> fromList(Object? raw) {
    if (raw is! List) return const [];
    return [
      for (final item in raw.whereType<Map>())
        if (item['message'] case final String message when message.isNotEmpty)
          CampaignCopyIssue(
            item['field'] as String? ?? '',
            item['phrase'] as String? ?? '',
            message,
            item['occurrence_id'] as String?,
          ),
    ];
  }
}

class CampaignOccurrenceLetter {
  const CampaignOccurrenceLetter({
    required this.occurrenceId,
    required this.ordinal,
    required this.letter,
    required this.revision,
    required this.etag,
    required this.previewCurrent,
    this.contentHash,
    this.provenance,
    this.currentGenerationItemId,
    this.copyIssues = const [],
  });

  final String occurrenceId;
  final int ordinal;
  final CampaignLetterDraft letter;
  final int revision;
  final String? contentHash;
  final String etag;
  final String? provenance;
  final String? currentGenerationItemId;
  final bool previewCurrent;
  final List<CampaignCopyIssue> copyIssues;

  Map<String, Object?> toStartEvidence() => <String, Object?>{
    'occurrence_id': occurrenceId,
    'content_revision': revision,
    'content_hash': contentHash,
  };

  static CampaignOccurrenceLetter? fromJson(Object? raw, {String? etag}) {
    if (raw is! Map) return null;
    final json = raw.cast<String, Object?>();
    final occurrenceId = (json['occurrence_id'] as String?)?.trim();
    if (occurrenceId == null || occurrenceId.isEmpty) return null;
    final content = json['content'];
    final contentJson = content is Map
        ? content.cast<String, Object?>()
        : <String, Object?>{};
    return CampaignOccurrenceLetter(
      occurrenceId: occurrenceId,
      ordinal: (json['ordinal'] as num?)?.toInt() ?? 0,
      letter: CampaignLetterDraft(
        subject: (contentJson['subject'] as String?)?.trim() ?? '',
        title: '',
        heading: (contentJson['heading'] as String?)?.trim() ?? '',
        body: (contentJson['body'] as String?)?.trim() ?? '',
        paragraphSecondary:
            (contentJson['paragraph_secondary'] as String?)?.trim() ?? '',
        ctaLabel: (contentJson['cta_label'] as String?)?.trim() ?? '',
      ),
      revision: (json['revision'] as num?)?.toInt() ?? 0,
      contentHash: (json['content_hash'] as String?)?.trim(),
      etag: etag ?? (json['etag'] as String?)?.trim() ?? '',
      provenance: (json['provenance'] as String?)?.trim(),
      currentGenerationItemId: (json['current_generation_item_id'] as String?)
          ?.trim(),
      previewCurrent: json['preview_current'] == true,
      copyIssues: CampaignCopyIssue.fromList(json['copy_issues']),
    );
  }
}

class CampaignStartResult {
  const CampaignStartResult({
    required this.campaignId,
    required this.lifecycleStatus,
    required this.occurrenceCount,
    required this.contentFreezeHash,
    this.startedAt,
  });

  final String campaignId;
  final String lifecycleStatus;
  final int occurrenceCount;
  final String contentFreezeHash;
  final DateTime? startedAt;

  static CampaignStartResult fromJson(Object? raw) {
    final json = raw is Map ? raw.cast<String, Object?>() : <String, Object?>{};
    return CampaignStartResult(
      campaignId: (json['campaign_id'] as String?)?.trim() ?? '',
      lifecycleStatus:
          (json['lifecycle_status'] as String?)?.trim() ?? 'sending',
      occurrenceCount: (json['occurrence_count'] as num?)?.toInt() ?? 0,
      contentFreezeHash: (json['content_freeze_hash'] as String?)?.trim() ?? '',
      startedAt: json['started_at'] is String
          ? DateTime.tryParse(json['started_at'] as String)?.toLocal()
          : null,
    );
  }
}

class CampaignOccurrencePreviewResult {
  const CampaignOccurrencePreviewResult({
    required this.sentTo,
    required this.letter,
  });

  final String? sentTo;
  final CampaignOccurrenceLetter? letter;

  static CampaignOccurrencePreviewResult fromJson(Object? raw) {
    final json = raw is Map ? raw.cast<String, Object?>() : <String, Object?>{};
    return CampaignOccurrencePreviewResult(
      sentTo: (json['sent_to'] as String?)?.trim(),
      letter: CampaignOccurrenceLetter.fromJson(json['letter']),
    );
  }
}

class CampaignGenerationResult {
  const CampaignGenerationResult({
    required this.generationId,
    required this.status,
    required this.eligibleCount,
    required this.protectedCount,
    required this.items,
  });

  final String generationId;
  final String status;
  final int eligibleCount;
  final int protectedCount;
  final List<Map<String, Object?>> items;

  static CampaignGenerationResult fromJson(Object? raw) {
    final json = raw is Map ? raw.cast<String, Object?>() : <String, Object?>{};
    final items = json['items'];
    return CampaignGenerationResult(
      generationId: (json['generation_id'] as String?)?.trim() ?? '',
      status: (json['status'] as String?)?.trim() ?? 'failed',
      eligibleCount: (json['eligible_count'] as num?)?.toInt() ?? 0,
      protectedCount: (json['protected_count'] as num?)?.toInt() ?? 0,
      items: items is List
          ? items
                .whereType<Map>()
                .map((item) => item.cast<String, Object?>())
                .toList(growable: false)
          : const <Map<String, Object?>>[],
    );
  }
}

class CampaignPreviewResult {
  const CampaignPreviewResult({required this.sentTo, required this.campaign});

  final String? sentTo;
  final OfferCampaign? campaign;

  static CampaignPreviewResult fromJson(Object? raw) {
    final json = raw is Map ? raw.cast<String, Object?>() : <String, Object?>{};
    final sentTo = json['sent_to'];
    return CampaignPreviewResult(
      sentTo: sentTo is String && sentTo.trim().isNotEmpty
          ? sentTo.trim()
          : null,
      campaign: OfferCampaign.fromJson(json['campaign']),
    );
  }
}

class CampaignDispatchResult {
  const CampaignDispatchResult({
    required this.queued,
    required this.suppressedOwnership,
    required this.suppressedConsent,
    required this.audienceTotal,
  });

  final int queued;
  final int suppressedOwnership;
  final int suppressedConsent;
  final int audienceTotal;

  static CampaignDispatchResult fromJson(Object? raw) {
    final json = raw is Map ? raw.cast<String, Object?>() : <String, Object?>{};
    int read(String key) {
      final value = json[key];
      if (value is int) return value;
      if (value is num) return value.toInt();
      return 0;
    }

    return CampaignDispatchResult(
      queued: read('queued'),
      suppressedOwnership: read('suppressed_ownership'),
      suppressedConsent: read('suppressed_consent'),
      audienceTotal: read('audience_total'),
    );
  }

  String get summaryLine {
    final buffer = StringBuffer('Brevet är på väg till $queued mottagare');
    if (suppressedOwnership > 0) {
      buffer.write('. $suppressedOwnership undantas på grund av kursägande');
    }
    if (suppressedConsent > 0) {
      buffer.write('. $suppressedConsent har tackat nej till lärarutskick');
    }
    return '$buffer.';
  }
}
