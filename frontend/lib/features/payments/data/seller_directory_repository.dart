import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'teacher_session_repository.dart';

final sellerDirectoryRepositoryProvider = Provider<SellerDirectoryRepository>((
  ref,
) {
  ref.watch(authSessionScopeProvider.select((scope) => scope.cacheKey));
  return SellerDirectoryRepository(ref.watch(apiClientProvider).raw);
});

final sellerVisibilityPresentationProvider =
    FutureProvider.autoDispose<SellerDirectoryBootstrap?>((ref) async {
      if (!ref.watch(authSessionScopeProvider).isAuthenticated) return null;
      return ref.watch(sellerDirectoryRepositoryProvider).bootstrap();
    });

class SellerDirectoryRefusal implements Exception {
  const SellerDirectoryRefusal(
    this.code,
    this.message,
    this.status,
    this.texts,
  );
  final String code, message;
  final int? status;
  final Map<String, String> texts;
}

Map<String, dynamic> _map(Object? value) {
  if (value is! Map) throw const FormatException('Directory object missing');
  return Map<String, dynamic>.from(value);
}

String _string(Object? value) {
  if (value is! String || value.trim().isEmpty) {
    throw const FormatException('Directory string missing');
  }
  return value;
}

String? _optionalString(Object? value) => value == null ? null : _string(value);
int _integer(Object? value) {
  if (value is! int || value < 0)
    throw const FormatException('Directory number invalid');
  return value;
}

List<Map<String, dynamic>> _rows(Object? value, {int limit = 20}) {
  if (value is! List || value.length > limit) {
    throw const FormatException('Directory page invalid');
  }
  return value.map(_map).toList(growable: false);
}

List<String> _actions(Object? value) {
  if (value is! List || value.any((e) => e is! String)) {
    throw const FormatException('Directory actions invalid');
  }
  return List<String>.unmodifiable(value.cast<String>());
}

DateTime sellerDirectoryDay(String value) {
  if (!RegExp(r'^\d{4}-\d{2}-\d{2}$').hasMatch(value)) {
    throw const FormatException('Directory date invalid');
  }
  final parts = value.split('-').map(int.parse).toList();
  final result = DateTime.utc(parts[0], parts[1], parts[2]);
  if (sellerDirectoryDayKey(result) != value) {
    throw const FormatException('Directory date invalid');
  }
  return result;
}

String sellerDirectoryDayKey(DateTime day) =>
    '${day.year.toString().padLeft(4, '0')}-'
    '${day.month.toString().padLeft(2, '0')}-'
    '${day.day.toString().padLeft(2, '0')}';

DateTime _instant(Object? value) {
  final raw = _string(value);
  if (!RegExp(r'(Z|[+-]\d{2}:\d{2})$').hasMatch(raw)) {
    throw const FormatException('Directory instant needs timezone');
  }
  return DateTime.parse(raw).toUtc();
}

class SellerDirectoryFilters {
  const SellerDirectoryFilters({
    this.familyRef,
    this.maxPriceSek,
    this.durationMinutes,
    this.fromDate,
    this.toDate,
    this.channel,
  });
  final String? familyRef, fromDate, toDate, channel;
  final int? maxPriceSek, durationMinutes;

  Map<String, dynamic> get query => {
    if (familyRef != null) 'family_ref': familyRef,
    if (maxPriceSek != null) 'max_price_sek': maxPriceSek,
    if (durationMinutes != null) 'duration_minutes': durationMinutes,
    if (fromDate != null) 'from_date': fromDate,
    if (toDate != null) 'to_date': toDate,
    if (channel != null) 'channel': channel,
  };
}

class SellerDirectoryOption {
  const SellerDirectoryOption({
    required this.source,
    required this.sellerId,
    required this.sessionId,
    required this.revisionId,
    required this.startsAt,
    required this.endsAt,
    required this.stockholmDay,
    required this.title,
    required this.displayName,
    required this.durationMinutes,
    required this.priceOre,
    required this.actions,
    this.windowId,
    this.slotId,
    this.familyTitle,
    this.categoryName,
  });
  factory SellerDirectoryOption.fromJson(Map<String, dynamic> json) {
    final source = _string(json['source']);
    final window = _optionalString(json['window_id']);
    final slot = _optionalString(json['slot_id']);
    if ((source != 'scheduled' && source != 'fixed') ||
        (source == 'scheduled' && (window == null || slot != null)) ||
        (source == 'fixed' && (slot == null || window != null)) ||
        json['currency'] != 'SEK' ||
        json['channel'] != 'phone') {
      throw const FormatException('Directory choice identity invalid');
    }
    final start = _instant(json['starts_at']);
    final end = _instant(json['ends_at']);
    final duration = _integer(json['duration_minutes']);
    if (duration <= 0 || end.difference(start).inSeconds != duration * 60) {
      throw const FormatException('Directory choice duration invalid');
    }
    return SellerDirectoryOption(
      source: source,
      sellerId: _string(json['seller_id']),
      sessionId: _string(json['session_id']),
      revisionId: _string(json['revision_id']),
      windowId: window,
      slotId: slot,
      startsAt: start,
      endsAt: end,
      stockholmDay: sellerDirectoryDay(_string(json['stockholm_day'])),
      title: _string(json['title']),
      displayName: _string(json['display_name']),
      familyTitle: _optionalString(json['family_title']),
      categoryName: _optionalString(json['category_name']),
      durationMinutes: duration,
      priceOre: _integer(json['price_ore']),
      actions: _actions(json['actions']),
    );
  }
  final String source, sellerId, sessionId, revisionId, title, displayName;
  final String? windowId, slotId, familyTitle, categoryName;
  final DateTime startsAt, endsAt, stockholmDay;
  final int durationMinutes, priceOre;
  final List<String> actions;
  String get selectionKey => [
    source,
    sellerId,
    sessionId,
    revisionId,
    windowId ?? slotId!,
    startsAt.toIso8601String(),
  ].join('/');
  SellerSessionOption get scheduledOption {
    if (source != 'scheduled') throw StateError('Not a scheduled choice');
    return SellerSessionOption(
      offerId: sessionId,
      revisionId: revisionId,
      windowId: windowId!,
      title: title,
      displayName: displayName,
      familyTitle: familyTitle,
      categoryName: categoryName,
      startsAt: startsAt,
      endsAt: endsAt,
      durationMinutes: durationMinutes,
      priceOre: priceOre,
      actions: actions,
    );
  }
}

class SellerDirectoryVariant {
  const SellerDirectoryVariant(
    this.revisionId,
    this.durationMinutes,
    this.priceOre,
  );
  final String revisionId;
  final int durationMinutes, priceOre;
}

class SellerDirectoryService {
  SellerDirectoryService.fromJson(Map<String, dynamic> json)
    : sessionRef = _string(json['session_ref']),
      title = _string(json['title']),
      basis = _string(json['basis']),
      familyRef = _optionalString(json['family_ref']),
      familyTitle = _optionalString(json['family_title']),
      diplomaTitle = _optionalString(json['diploma_title']),
      categoryName = _optionalString(json['category_name']),
      next = SellerDirectoryOption.fromJson(_map(json['next'])),
      variants = _rows(json['variants'], limit: 100)
          .map(
            (v) => SellerDirectoryVariant(
              _string(v['revision_id']),
              _integer(v['duration_minutes']),
              _integer(v['price_ore']),
            ),
          )
          .toList(),
      actions = _actions(json['actions']) {
    if (!const ['teacher', 'pro'].contains(basis) ||
        next.sessionId != sessionRef ||
        variants.isEmpty ||
        !variants.any(
          (v) =>
              v.revisionId == next.revisionId &&
              v.durationMinutes == next.durationMinutes &&
              v.priceOre == next.priceOre,
        )) {
      throw const FormatException('Directory service identity invalid');
    }
  }
  final String sessionRef, title, basis;
  final String? familyRef, familyTitle, diplomaTitle, categoryName;
  final List<SellerDirectoryVariant> variants;
  final SellerDirectoryOption next;
  final List<String> actions;
}

class SellerDirectoryCard {
  SellerDirectoryCard.fromJson(Map<String, dynamic> json)
    : sellerRef = _string(json['seller_ref']),
      profileUserId = _string(json['profile_user_id']),
      displayName = _string(json['display_name']),
      photoUrl = _optionalString(json['photo_url']),
      services = _rows(
        json['services'],
      ).map(SellerDirectoryService.fromJson).toList(),
      hasMoreServices = json['has_more_services'] == true,
      next = SellerDirectoryOption.fromJson(_map(json['next'])),
      actions = _actions(json['actions']) {
    if (next.sellerId != profileUserId ||
        services.any((s) => s.next.sellerId != profileUserId)) {
      throw const FormatException('Directory seller identity invalid');
    }
  }
  final String sellerRef, profileUserId, displayName;
  final String? photoUrl;
  final List<SellerDirectoryService> services;
  final bool hasMoreServices;
  final SellerDirectoryOption next;
  final List<String> actions;
}

class SellerDirectoryBounds {
  SellerDirectoryBounds.fromJson(Map<String, dynamic> data)
    : today = sellerDirectoryDay(_string(data['stockholm_today'])),
      lastDay = sellerDirectoryDay(_string(data['last_day'])),
      horizonEndsAt = _instant(data['horizon_ends_at']) {
    if (lastDay.isBefore(today))
      throw const FormatException('Directory bounds invalid');
  }
  final DateTime today, lastDay, horizonEndsAt;
}

class SellerDirectoryFilterOptions {
  SellerDirectoryFilterOptions.fromJson(Map<String, dynamic> json)
    : families = {
        for (final row in _rows(json['families'], limit: 10000))
          _string(row['ref']): _string(row['label']),
      },
      durations = List<int>.unmodifiable(
        (json['durations_minutes'] as List).map(_integer),
      ),
      channels = _actions(json['channels']) {
    if (_map(json['dates'])['zone'] != 'Europe/Stockholm' ||
        channels.any((channel) => channel != 'phone')) {
      throw const FormatException('Directory filters invalid');
    }
  }
  final Map<String, String> families;
  final List<int> durations;
  final List<String> channels;
}

class SellerDirectoryPage {
  SellerDirectoryPage(Map<String, dynamic> data, this.texts)
    : items = _rows(data['items']).map(SellerDirectoryCard.fromJson).toList(),
      nextCursor = _optionalString(data['next_cursor']),
      availableFilters = SellerDirectoryFilterOptions.fromJson(
        _map(data['available_filters']),
      ),
      bounds = SellerDirectoryBounds.fromJson(data) {
    if (items.any((card) => card.services.length > 3)) {
      throw const FormatException('Directory preview too large');
    }
  }
  final List<SellerDirectoryCard> items;
  final String? nextCursor;
  final SellerDirectoryFilterOptions availableFilters;
  final SellerDirectoryBounds bounds;
  final Map<String, String> texts;
}

class SellerDirectoryDetail {
  SellerDirectoryDetail(Map<String, dynamic> data, this.texts)
    : seller = SellerDirectoryCard.fromJson(_map(data['seller'])),
      sellerKind = _string(data['seller_kind']),
      nextCursor = _optionalString(data['next_cursor']),
      bounds = SellerDirectoryBounds.fromJson(data) {
    if (!const ['private_person', 'trader'].contains(sellerKind)) {
      throw const FormatException('Directory seller declaration invalid');
    }
  }
  final SellerDirectoryCard seller;
  final String sellerKind;
  final String? nextCursor;
  final SellerDirectoryBounds bounds;
  final Map<String, String> texts;
}

class SellerDirectoryOptions {
  SellerDirectoryOptions(Map<String, dynamic> data, this.texts)
    : sellerRef = _string(data['seller_ref']),
      sessionRef = _string(data['session_ref']),
      selectedDay = sellerDirectoryDay(_string(data['selected_day'])),
      items = _rows(
        data['options'],
      ).map(SellerDirectoryOption.fromJson).toList(),
      nextCursor = _optionalString(data['next_cursor']),
      bounds = SellerDirectoryBounds.fromJson(data);
  final String sellerRef, sessionRef;
  final DateTime selectedDay;
  final List<SellerDirectoryOption> items;
  final String? nextCursor;
  final SellerDirectoryBounds bounds;
  final Map<String, String> texts;
}

class SellerListingChoice {
  SellerListingChoice(Map<String, dynamic> data, this.texts)
    : choice = _string(data['choice']),
      revision = _string(data['revision']),
      noticeVersion = _string(data['notice_version']),
      noticeIsCurrent = data['notice_is_current'] == true,
      actions = _actions(data['actions']) {
    if (!const ['unset', 'yes', 'no'].contains(choice)) {
      throw const FormatException('Directory listing choice invalid');
    }
  }
  final String choice, revision, noticeVersion;
  final bool noticeIsCurrent;
  final List<String> actions;
  final Map<String, String> texts;
}


String _listingExportUuid(Object? value) {
  final raw = _string(value);
  if (!RegExp(
    r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$',
    caseSensitive: false,
  ).hasMatch(raw)) {
    throw const FormatException('Listing export identity invalid');
  }
  return raw;
}

String _listingExportInstant(Object? value) {
  final raw = _string(value);
  _instant(raw);
  return raw;
}

class SellerListingExportItem {
  SellerListingExportItem(Map<String, dynamic> data)
    : commandId = _listingExportUuid(data['command_id']),
      operation = _string(data['operation']),
      result = _string(data['result']),
      recordedAt = _listingExportInstant(data['recorded_at']),
      revision = _listingExportUuid(data['revision']),
      choice = _optionalString(data['choice']),
      noticeVersion = _optionalString(data['notice_version']),
      decidedAt = data['decided_at'] == null
          ? null
          : _listingExportInstant(data['decided_at']),
      contentRetained = data['content_retained'] == true {
    const results = {
      'listing_choice_save': 'saved',
      'listing_choice_withdraw': 'withdrawn',
    };
    if (data['content_retained'] is! bool || results[operation] != result) {
      throw const FormatException('Listing export receipt invalid');
    }
    if (contentRetained) {
      if (!const ['yes', 'no'].contains(choice) ||
          noticeVersion == null ||
          decidedAt == null ||
          (operation == 'listing_choice_withdraw' && choice != 'no')) {
        throw const FormatException('Listing export retained content invalid');
      }
    } else if (choice != null || noticeVersion != null || decidedAt != null) {
      throw const FormatException('Listing export erased content returned');
    }
  }

  final String commandId, operation, result, recordedAt, revision;
  final String? choice, noticeVersion, decidedAt;
  final bool contentRetained;

  Map<String, dynamic> toJson() => {
    'command_id': commandId,
    'operation': operation,
    'result': result,
    'recorded_at': recordedAt,
    'revision': revision,
    'choice': choice,
    'notice_version': noticeVersion,
    'decided_at': decidedAt,
    'content_retained': contentRetained,
  };
}

class SellerListingExportPage {
  SellerListingExportPage(Map<String, dynamic> data, this.texts)
    : exportRef = _listingExportUuid(data['export_ref']),
      exportedAt = _listingExportInstant(data['exported_at']),
      fileName = _string(data['file_name']),
      items = List.unmodifiable(
        _rows(data['items'], limit: 100).map(SellerListingExportItem.new),
      ),
      nextCursor = _optionalString(data['next_cursor']) {
    final match = RegExp(
      r'^aveli-saljarlista-(\d{4}-\d{2}-\d{2})\.json$',
    ).firstMatch(fileName);
    if (match == null) {
      throw const FormatException('Listing export file name invalid');
    }
    sellerDirectoryDay(match.group(1)!);
  }

  final String exportRef, exportedAt, fileName;
  final List<SellerListingExportItem> items;
  final String? nextCursor;
  final Map<String, String> texts;
}

class SellerListingExportFile {
  const SellerListingExportFile(this.fileName, this.data);
  final String fileName;
  final Map<String, dynamic> data;
}

class SellerListingExportCollector {
  SellerListingExportPage? _first;
  final _items = <SellerListingExportItem>[];
  final _commands = <String>{}, _cursors = <String>{};
  String? nextCursor;
  bool isComplete = false;

  void add(SellerListingExportPage page) {
    final first = _first;
    if (isComplete ||
        (first != null &&
            (page.exportRef != first.exportRef ||
                page.exportedAt != first.exportedAt ||
                page.fileName != first.fileName))) {
      throw const FormatException('Listing export pages changed');
    }
    if (page.nextCursor != null && !_cursors.add(page.nextCursor!)) {
      throw const FormatException('Listing export cursor repeated');
    }
    for (final item in page.items) {
      if (!_commands.add(item.commandId)) {
        throw const FormatException('Listing export receipt repeated');
      }
      _items.add(item);
    }
    _first ??= page;
    nextCursor = page.nextCursor;
    isComplete = nextCursor == null;
  }

  SellerListingExportFile finish() {
    final first = _first;
    if (!isComplete || first == null) {
      throw const FormatException('Listing export incomplete');
    }
    return SellerListingExportFile(
      first.fileName,
      Map.unmodifiable({
        'export_ref': first.exportRef,
        'exported_at': first.exportedAt,
        'file_name': first.fileName,
        'items': List.unmodifiable([
          for (final item in _items) Map.unmodifiable(item.toJson()),
        ]),
        'next_cursor': null,
      }),
    );
  }
}

class SellerDirectoryBootstrap {
  const SellerDirectoryBootstrap(this.actions, this.texts);
  final List<String> actions;
  final Map<String, String> texts;
}

class SellerDirectoryRepository {
  SellerDirectoryRepository(this.client);
  final Dio client;

  Future<Map<String, dynamic>> _request(
    String method,
    String path, {
    Map<String, dynamic>? query,
    Map<String, dynamic>? body,
  }) async {
    try {
      final result = await client.request<Object?>(
        path,
        queryParameters: query,
        data: body,
        options: Options(method: method, headers: kApiDarkSurfaceReadHeaders),
      );
      final reply = _map(result.data);
      _presentation(reply);
      return reply;
    } on DioException catch (error) {
      final raw = error.response?.data;
      if (raw is Map) {
        final reply = _map(raw);
        final texts = _presentation(reply);
        final detail = _map(reply['detail']);
        throw SellerDirectoryRefusal(
          _string(detail['code']),
          _string(detail['message']),
          error.response?.statusCode,
          texts,
        );
      }
      rethrow;
    }
  }

  Map<String, String> _presentation(Map<String, dynamic> reply) {
    final presentation = _map(reply['presentation']);
    if (presentation['bundle_id'] != 'dpp.marketplace.sellers.v1' ||
        presentation['locale'] != 'sv-SE') {
      throw const FormatException('Directory presentation mismatch');
    }
    final texts = _map(reply['texts']);
    if (texts.values.any((value) => value is! String)) {
      throw const FormatException('Directory text invalid');
    }
    return Map<String, String>.unmodifiable(texts.cast<String, String>());
  }

  Future<SellerDirectoryBootstrap> bootstrap() async {
    final reply = await _request('GET', ApiPaths.sellerDirectoryTexts);
    return SellerDirectoryBootstrap(
      _actions(_map(reply['data'])['actions']),
      _presentation(reply),
    );
  }

  Future<SellerDirectoryPage> sellers({
    SellerDirectoryFilters filters = const SellerDirectoryFilters(),
    String? cursor,
  }) async {
    final reply = await _request(
      'GET',
      ApiPaths.sellerDirectory,
      query: {...filters.query, if (cursor != null) 'cursor': cursor},
    );
    return SellerDirectoryPage(_map(reply['data']), _presentation(reply));
  }

  Future<SellerDirectoryDetail> seller(
    String sellerRef, {
    SellerDirectoryFilters filters = const SellerDirectoryFilters(),
    String? cursor,
  }) async {
    final reply = await _request(
      'GET',
      ApiPaths.sellerDirectorySeller(sellerRef),
      query: {...filters.query, if (cursor != null) 'cursor': cursor},
    );
    final result = SellerDirectoryDetail(
      _map(reply['data']),
      _presentation(reply),
    );
    if (result.seller.sellerRef != sellerRef) {
      throw const FormatException('Directory requested seller mismatch');
    }
    return result;
  }

  Future<SellerDirectoryOptions> options(
    String sellerRef,
    String sessionRef, {
    required String day,
    required String profileUserId,
    SellerDirectoryFilters filters = const SellerDirectoryFilters(),
    String? cursor,
  }) async {
    sellerDirectoryDay(day);
    final reply = await _request(
      'GET',
      ApiPaths.sellerDirectoryOptions(sellerRef, sessionRef),
      query: {
        ...filters.query,
        'day': day,
        if (cursor != null) 'cursor': cursor,
      },
    );
    final result = SellerDirectoryOptions(
      _map(reply['data']),
      _presentation(reply),
    );
    if (result.sellerRef != sellerRef ||
        result.sessionRef != sessionRef ||
        sellerDirectoryDayKey(result.selectedDay) != day ||
        result.items.any(
          (option) =>
              option.sellerId != profileUserId ||
              option.sessionId != sessionRef ||
              sellerDirectoryDayKey(option.stockholmDay) != day,
        )) {
      throw const FormatException('Directory requested choice mismatch');
    }
    return result;
  }

  Future<SellerListingChoice> listingChoice() async {
    final reply = await _request('GET', ApiPaths.sellerListingChoice);
    return SellerListingChoice(_map(reply['data']), _presentation(reply));
  }

  Future<void> saveChoice({
    required String commandId,
    required String revision,
    required String choice,
    required String noticeVersion,
  }) async {
    final reply = await _request(
      'PUT',
      ApiPaths.sellerListingChoice,
      body: {
        'command_id': commandId,
        'expected_revision': revision,
        'choice': choice,
        'notice_version': noticeVersion,
      },
    );
    final data = _map(reply['data']);
    if (data['command_id'] != commandId || data['result'] != 'saved') {
      throw const FormatException('Directory choice receipt mismatch');
    }
    _string(data['revision']);
  }


  Future<SellerListingExportPage> listingExportPage({String? cursor}) async {
    final reply = await _request(
      'GET',
      ApiPaths.sellerListingExport,
      query: {if (cursor != null) 'cursor': cursor},
    );
    return SellerListingExportPage(_map(reply['data']), _presentation(reply));
  }

  Future<void> withdraw({required String commandId}) async {
    final reply = await _request(
      'POST',
      ApiPaths.sellerListingWithdrawals,
      body: {'command_id': commandId},
    );
    final data = _map(reply['data']);
    if (data['command_id'] != commandId ||
        data['result'] != 'withdrawn' ||
        data.containsKey('revision')) {
      throw const FormatException('Directory withdrawal receipt mismatch');
    }
  }
}
