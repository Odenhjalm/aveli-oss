library;

import 'package:dio/dio.dart';

import 'package:aveli/api/api_client.dart';

import 'offer_campaign_models.dart';

class OfferCampaignRepository {
  OfferCampaignRepository({required ApiClient client}) : _client = client;

  final ApiClient _client;

  Future<OfferCampaign?> createCampaign({
    required String specialOfferId,
    required DateTime startsAt,
    required DateTime endsAt,
    required CampaignAudienceKind audienceKind,
    CampaignLetterDraft? letter,
    String contentSourceKind = 'legacy_campaign',
  }) async {
    final Response<Object?> response = await _client.raw.post<Object?>(
      '/api/teachers/special-offers/$specialOfferId/campaigns',
      data: <String, Object?>{
        'starts_at': startsAt.toUtc().toIso8601String(),
        'ends_at': endsAt.toUtc().toIso8601String(),
        'audience_kind': audienceKind.wireValue,
        'content_source_kind': contentSourceKind,
        if (letter != null) 'letter': letter.toJson(),
      },
    );
    return OfferCampaign.fromJson(response.data);
  }

  Future<OfferCampaign?> updateCampaign({
    required String campaignId,
    required DateTime startsAt,
    required DateTime endsAt,
    required CampaignAudienceKind audienceKind,
    CampaignLetterDraft? letter,
  }) async {
    final Response<Object?> response = await _client.raw.patch<Object?>(
      '/api/teachers/offer-campaigns/$campaignId',
      data: <String, Object?>{
        'starts_at': startsAt.toUtc().toIso8601String(),
        'ends_at': endsAt.toUtc().toIso8601String(),
        'audience_kind': audienceKind.wireValue,
        if (letter != null) 'letter': letter.toJson(),
      },
    );
    return OfferCampaign.fromJson(response.data);
  }

  Future<CampaignPreviewResult> sendPreview(String campaignId) async {
    final Response<Object?> response = await _client.raw.post<Object?>(
      '/api/teachers/offer-campaigns/$campaignId/test-send',
    );
    return CampaignPreviewResult.fromJson(response.data);
  }

  Future<CampaignSchedule> getSchedule(String campaignId) async {
    final response = await _client.raw.get<Object?>(
      '/api/teachers/offer-campaigns/$campaignId/occurrences',
    );
    return CampaignSchedule.fromJson(response.data);
  }

  Future<CampaignSchedule> replaceSchedule({
    required String campaignId,
    required int expectedRevision,
    required List<CampaignOccurrence> occurrences,
  }) async {
    final response = await _client.raw.put<Object?>(
      '/api/teachers/offer-campaigns/$campaignId/occurrences',
      data: <String, Object?>{
        'expected_revision': expectedRevision,
        'occurrences': occurrences.map((item) => item.toJson()).toList(),
      },
    );
    return CampaignSchedule.fromJson(response.data);
  }

  Future<List<CampaignOccurrenceLetter>> listOccurrenceLetters(
    String campaignId,
  ) async {
    final response = await _client.raw.get<Object?>(
      '/api/teachers/offer-campaigns/$campaignId/occurrence-letters',
    );
    final data = response.data;
    final items = data is Map ? data.cast<String, Object?>()['items'] : null;
    return items is List
        ? items
              .map(CampaignOccurrenceLetter.fromJson)
              .whereType<CampaignOccurrenceLetter>()
              .toList(growable: false)
        : const <CampaignOccurrenceLetter>[];
  }

  Future<CampaignOccurrenceLetter?> getOccurrenceLetter({
    required String campaignId,
    required String occurrenceId,
  }) async {
    final response = await _client.raw.get<Object?>(
      '/api/teachers/offer-campaigns/$campaignId/occurrence-letters/$occurrenceId',
    );
    return CampaignOccurrenceLetter.fromJson(
      response.data,
      etag: response.headers.value('etag'),
    );
  }

  Future<CampaignOccurrenceLetter?> updateOccurrenceLetter({
    required String campaignId,
    required String occurrenceId,
    required String etag,
    required CampaignLetterDraft letter,
  }) async {
    final response = await _client.raw.patch<Object?>(
      '/api/teachers/offer-campaigns/$campaignId/occurrence-letters/$occurrenceId',
      data: letter.toOccurrenceJson(),
      options: Options(headers: <String, Object?>{'If-Match': etag}),
    );
    return CampaignOccurrenceLetter.fromJson(
      response.data,
      etag: response.headers.value('etag'),
    );
  }

  Future<List<CampaignOccurrenceLetter>> promoteLegacyDraft({
    required String campaignId,
    required int expectedScheduleRevision,
    required String expectedScheduleHash,
  }) async {
    final response = await _client.raw.post<Object?>(
      '/api/teachers/offer-campaigns/$campaignId/occurrence-letters/promote',
      data: <String, Object?>{
        'expected_schedule_revision': expectedScheduleRevision,
        'expected_schedule_hash': expectedScheduleHash,
      },
    );
    final data = response.data;
    final items = data is Map ? data.cast<String, Object?>()['items'] : null;
    return items is List
        ? items
              .map(CampaignOccurrenceLetter.fromJson)
              .whereType<CampaignOccurrenceLetter>()
              .toList(growable: false)
        : const <CampaignOccurrenceLetter>[];
  }

  Future<CampaignOccurrencePreviewResult> sendOccurrencePreview({
    required String campaignId,
    required String occurrenceId,
  }) async {
    final response = await _client.raw.post<Object?>(
      '/api/teachers/offer-campaigns/$campaignId/occurrence-letters/$occurrenceId/test-send',
    );
    return CampaignOccurrencePreviewResult.fromJson(response.data);
  }

  Future<CampaignGenerationResult> requestGeneration({
    required String campaignId,
    required String requestId,
    required CampaignSchedule schedule,
    required List<CampaignOccurrenceLetter> targets,
  }) async {
    final response = await _client.raw.post<Object?>(
      '/api/teachers/offer-campaigns/$campaignId/occurrence-letters/generate',
      data: <String, Object?>{
        'request_id': requestId,
        'expected_schedule_revision': schedule.revision,
        'expected_schedule_hash': schedule.scheduleHash,
        'targets': [
          for (final target in targets)
            <String, Object?>{
              'occurrence_id': target.occurrenceId,
              'content_revision': target.revision,
              'content_hash': target.contentHash,
              if (target.provenance == 'generated' &&
                  target.currentGenerationItemId != null)
                'replace_generation_item_id': target.currentGenerationItemId,
            },
        ],
      },
    );
    return CampaignGenerationResult.fromJson(response.data);
  }

  Future<CampaignGenerationResult> getGeneration({
    required String campaignId,
    required String generationId,
  }) async {
    final response = await _client.raw.get<Object?>(
      '/api/teachers/offer-campaigns/$campaignId/occurrence-letter-generations/$generationId',
    );
    return CampaignGenerationResult.fromJson(response.data);
  }

  Future<OfferCampaign?> discardDraft(String campaignId) async {
    final Response<Object?> response = await _client.raw.post<Object?>(
      '/api/teachers/offer-campaigns/$campaignId/discard',
    );
    return OfferCampaign.fromJson(response.data);
  }

  Future<OfferCampaign?> cancelActive(String campaignId) async {
    final Response<Object?> response = await _client.raw.post<Object?>(
      '/api/teachers/offer-campaigns/$campaignId/cancel',
    );
    final data = response.data;
    if (data is! Map) return null;
    return OfferCampaign.fromJson(data.cast<String, Object?>()['campaign']);
  }

  Future<List<OfferCampaign>> listCampaigns() async {
    final Response<Object?> response = await _client.raw.get<Object?>(
      '/api/teachers/offer-campaigns',
    );
    final data = response.data;
    if (data is! Map) return const <OfferCampaign>[];
    final items = data.cast<String, Object?>()['items'];
    if (items is! List) return const <OfferCampaign>[];
    return items
        .map(OfferCampaign.fromJson)
        .whereType<OfferCampaign>()
        .toList(growable: false);
  }

  Future<CampaignAudienceSummary> refreshAudience({
    required String campaignId,
    CampaignAudienceKind? audienceKind,
  }) async {
    final Response<Object?> response = await _client.raw.post<Object?>(
      '/api/teachers/offer-campaigns/$campaignId/audience',
      data: <String, Object?>{
        if (audienceKind != null) 'audience_kind': audienceKind.wireValue,
      },
    );
    final data = response.data;
    return CampaignAudienceSummary.fromJson(
      data is Map ? data.cast<String, Object?>() : null,
    );
  }

  Future<CampaignDispatchResult> sendCampaign(String campaignId) async {
    final Response<Object?> response = await _client.raw.post<Object?>(
      '/api/teachers/offer-campaigns/$campaignId/send',
    );
    return CampaignDispatchResult.fromJson(response.data);
  }

  Future<CampaignStartResult> startOccurrenceCampaign({
    required String campaignId,
    required CampaignSchedule schedule,
    required List<CampaignOccurrenceLetter> letters,
  }) async {
    final Response<Object?> response = await _client.raw.post<Object?>(
      '/api/teachers/offer-campaigns/$campaignId/send',
      data: <String, Object?>{
        'expected_schedule_revision': schedule.revision,
        'expected_schedule_hash': schedule.scheduleHash,
        'contents': letters.map((item) => item.toStartEvidence()).toList(),
      },
    );
    return CampaignStartResult.fromJson(response.data);
  }
}

String? campaignErrorCode(Object error) {
  if (error is! DioException) return null;
  final data = error.response?.data;
  if (data is Map) {
    final detail = data.cast<String, Object?>()['detail'];
    if (detail is String && detail.trim().isNotEmpty) return detail.trim();
  }
  return null;
}

({String message, List<CampaignCopyIssue> issues})? campaignCopyError(
  Object error,
) {
  if (error is! DioException ||
      campaignErrorCode(error) != 'education_campaign_copy_conflict') {
    return null;
  }
  final data = error.response?.data;
  if (data is! Map) return null;
  return (
    message:
        data['message'] as String? ??
        'Kontrollera brevets uppgifter mot erbjudandet.',
    issues: CampaignCopyIssue.fromList(data['issues']),
  );
}
