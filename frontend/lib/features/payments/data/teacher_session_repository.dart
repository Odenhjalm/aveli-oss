import 'package:dio/dio.dart';
import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';

class TeacherSessionsDark implements Exception {
  const TeacherSessionsDark();
}

class TeacherSessionRefusal implements Exception {
  const TeacherSessionRefusal(this.code, this.message, this.status);
  final String code;
  final String message;
  final int? status;
}

class TeacherSlot {
  const TeacherSlot({
    required this.slotId,
    required this.startsAt,
    required this.endsAt,
    required this.state,
  });
  final String slotId;
  final DateTime startsAt;
  final DateTime endsAt;
  final String state;
}

class TeacherOffer {
  const TeacherOffer({
    required this.sessionId,
    required this.title,
    required this.durationMinutes,
    required this.priceOre,
    required this.slots,
    this.familyTitle,
    this.categoryName,
  });
  final String sessionId;
  final String title;
  final int durationMinutes;
  final int priceOre;
  final List<TeacherSlot> slots;

  final String? familyTitle;
  final String? categoryName;
}

class SellerFamily {
  const SellerFamily({required this.familyId, required this.title});
  final String familyId;
  final String title;
}

class OpenSlot {
  const OpenSlot({
    required this.slotId,
    required this.title,
    required this.teacherName,
    required this.startsAt,
    required this.endsAt,
    required this.durationMinutes,
    required this.priceOre,
    this.familyTitle,
    this.categoryName,
  });
  final String slotId;
  final String title;
  final String? teacherName;

  final String? familyTitle;
  final String? categoryName;
  final DateTime startsAt;
  final DateTime endsAt;
  final int durationMinutes;
  final int priceOre;
}

class TeacherBooking {
  const TeacherBooking({
    required this.reservationId,
    required this.state,
    required this.title,
    required this.startsAt,
    required this.priceOre,
    required this.expiresAt,
    required this.refundedOre,
    this.sellerName,
    this.sellerStatus,
    this.buyerTermsVersion,
  });
  final String reservationId;
  final String state;
  final String title;
  final DateTime startsAt;
  final int? priceOre;
  final DateTime? expiresAt;
  final int? refundedOre;
  final String? sellerName;
  final String? sellerStatus;
  final String? buyerTermsVersion;
}

class SessionTerms {
  const SessionTerms({
    required this.versionRef,
    required this.documentSha256,
    required this.text,
    this.accepted = false,
    this.acceptedStatus,
    this.acceptedAt,
    this.traderFields = const [],
  });
  final String versionRef;
  final String documentSha256;
  final String text;
  final bool accepted;
  final String? acceptedStatus;
  final DateTime? acceptedAt;
  final List<String> traderFields;
}

class CalendarEntry {
  const CalendarEntry({
    required this.kind,
    required this.role,
    required this.state,
    required this.ref,
    required this.title,
    required this.startsAt,
    required this.endsAt,
    required this.durationMinutes,
    required this.priceOre,
    required this.providerName,
    required this.requirement,
    required this.conflicts,
  });
  final String kind;
  final String role;
  final String state;
  final String ref;
  final String title;
  final DateTime startsAt;
  final DateTime endsAt;
  final int durationMinutes;
  final int? priceOre;
  final String? providerName;
  final String requirement;
  final bool conflicts;
}

class BookingMoney {
  const BookingMoney({
    required this.reservationId,
    required this.state,
    required this.actions,
    this.release,
    this.freeCancelUntil,
    this.withdrawalUntil,
    this.withdrawalReceiptAt,
    this.releaseTimerAt,
    this.refundBasis,
    this.refundProviderState,
    this.refundBookedOn,
    this.caseReason,
    this.caseOpen = false,
    this.caseEscalated = false,
    this.caseOutcome,
    this.caseRefundDueAt,
    this.caseNote,
    this.startsAt,
    this.priceOre,
    this.viewer = 'buyer',
    this.kind = 'objection',
    this.operation,
    this.compensationState,
    this.payoutStatus,
    this.payoutReadAt,
    this.debtDueAt,
    this.earlyStartRequestedAt,
  });

  final DateTime? earlyStartRequestedAt;

  final DateTime? debtDueAt;

  final String kind;

  final String? operation;

  final String? compensationState;

  final String? payoutStatus;
  final DateTime? payoutReadAt;

  final String viewer;
  final DateTime? startsAt;
  final int? priceOre;
  final String reservationId;
  final String state;
  final List<String> actions;
  final String? release;
  final DateTime? freeCancelUntil;
  final DateTime? withdrawalUntil;
  final DateTime? withdrawalReceiptAt;
  final DateTime? releaseTimerAt;
  final String? refundBasis;
  final String? refundProviderState;
  final String? refundBookedOn;
  final String? caseReason;
  final bool caseOpen;
  final bool caseEscalated;
  final String? caseOutcome;
  final DateTime? caseRefundDueAt;
  final String? caseNote;

  static DateTime? _at(Object? v) =>
      v is String ? DateTime.parse(v).toLocal() : null;

  factory BookingMoney.fromJson(Map data) {
    final refund = data['refund'] is Map ? data['refund'] as Map : null;
    final c = data['case'] is Map ? data['case'] as Map : null;
    final comp = data['compensation'] is Map
        ? data['compensation'] as Map
        : null;
    final payout = data['account_bank_payout'] is Map
        ? data['account_bank_payout'] as Map
        : null;
    return BookingMoney(
      reservationId: '${data['reservation_id']}',
      state: '${data['state']}',
      actions: [for (final a in (data['actions'] as List? ?? const [])) '$a'],
      release: data['release'] as String?,
      freeCancelUntil: _at(data['free_cancel_until']),
      withdrawalUntil: _at(data['withdrawal_until']),
      withdrawalReceiptAt: _at(data['withdrawal_receipt_at']),
      releaseTimerAt: _at(data['release_timer_at']),
      refundBasis: refund?['basis'] as String?,
      refundProviderState: refund?['provider_state'] as String?,
      refundBookedOn: refund?['booked_on'] as String?,
      caseReason: c?['reason'] as String?,
      caseOpen: c?['open'] == true,
      caseEscalated: c?['escalated'] == true,
      caseOutcome: c?['outcome'] as String?,
      caseRefundDueAt: _at(c?['refund_due_at']),
      caseNote: data['note'] as String?,
      startsAt: _at(data['starts_at']),
      priceOre: data['price_ore'] as int?,
      viewer: (data['viewer'] as String?) ?? 'buyer',
      kind: (data['kind'] as String?) ?? 'objection',
      operation: data['operation'] as String?,
      compensationState: comp?['state'] as String?,
      payoutStatus: payout?['status'] as String?,
      payoutReadAt: _at(payout?['read_at']),
      debtDueAt: _at(comp?['debt_due_at']),
      earlyStartRequestedAt: _at(data['early_start_requested_at']),
    );
  }
}

const bookingMoneyCommands = {
  'cancel': 'cancellations',
  'confirm_held': 'confirmations',
  'object': 'objections',
  'withdraw_objection': 'objection-withdrawals',
  'report_not_held': 'not-held-reports',
  'withdraw_contract': 'withdrawals',
  'request_early_start': 'early-starts',
};

class SellerDebt {
  const SellerDebt({
    required this.reservationId,
    required this.amountOre,
    required this.dueAt,
    required this.overdue,
  });
  final String reservationId;
  final int amountOre;
  final DateTime dueAt;
  final bool overdue;

  factory SellerDebt.fromJson(Map data) => SellerDebt(
    reservationId: '${data['reservation_id']}',
    amountOre: data['amount_ore'] as int,
    dueAt: DateTime.parse('${data['due_at']}').toLocal(),
    overdue: data['overdue'] == true,
  );
}

class FeeInvoice {
  const FeeInvoice({
    required this.id,
    required this.number,
    required this.kind,
    required this.issuedOn,
    required this.sessionStartsAt,
    required this.sessionPriceOre,
    required this.feeOre,
    required this.netOre,
    required this.vatOre,
    required this.rateBp,
    required this.issuer,
    this.creditsNumber,
    this.recipient,
  });

  final String id;
  final int number;
  final String kind;
  final String issuedOn;
  final DateTime sessionStartsAt;
  final int sessionPriceOre;
  final int feeOre;
  final int netOre;
  final int vatOre;
  final int rateBp;
  final Map<String, String> issuer;
  final int? creditsNumber;
  final Map<String, String>? recipient;

  static Map<String, String> _strings(Object? m) => {
    for (final e in (m as Map).entries) '${e.key}': '${e.value}',
  };

  factory FeeInvoice.fromJson(Map data) => FeeInvoice(
    id: '${data['invoice_id']}',
    number: data['number'] as int,
    kind: '${data['kind']}',
    issuedOn: '${data['issued_on']}',
    sessionStartsAt: DateTime.parse('${data['session_starts_at']}').toLocal(),
    sessionPriceOre: data['session_price_ore'] as int,
    feeOre: data['fee_ore'] as int,
    netOre: data['net_ore'] as int,
    vatOre: data['vat_ore'] as int,
    rateBp: data['rate_bp'] as int,
    issuer: _strings(data['issuer']),
    creditsNumber: data['credits_number'] as int?,
    recipient: data['recipient'] is Map ? _strings(data['recipient']) : null,
  );
}

class TeacherSessionPage<T> {
  const TeacherSessionPage(this.items, this.texts);
  final List<T> items;
  final Map<String, String> texts;
}

enum CompanySessionPreparationState {
  notConfigured,
  unanswered,
  answered,
  unavailable,
}

class CompanySessionPerformerDetails {
  const CompanySessionPerformerDetails({
    required this.orderId,
    required this.buyerDisplayName,
    required this.telephone,
    required this.question,
    required this.answer,
    required this.preparationState,
    required this.contactAvailable,
  });

  final String orderId;
  final String? buyerDisplayName;
  final String? telephone;
  final String? question;
  final String? answer;
  final CompanySessionPreparationState preparationState;
  final bool contactAvailable;

  factory CompanySessionPerformerDetails.fromJson(Map<String, dynamic> data) {
    String? text(String field) {
      final value = data[field];
      if (value != null && value is! String) {
        throw const FormatException('Invalid performer booking details');
      }
      return value as String?;
    }

    final id = text('order_id');
    final telephone = text('telephone');
    final question = text('question');
    final answer = text('answer');
    final contactAvailable = data['contact_available'];
    final state = switch (data['preparation_state']) {
      'not_configured' => CompanySessionPreparationState.notConfigured,
      'unanswered' => CompanySessionPreparationState.unanswered,
      'answered' => CompanySessionPreparationState.answered,
      'unavailable' => CompanySessionPreparationState.unavailable,
      _ => throw const FormatException('Invalid performer preparation state'),
    };
    if (id == null || id.isEmpty || contactAvailable is! bool ||
        (contactAvailable && (telephone == null || telephone.trim().isEmpty)) ||
        ((state == CompanySessionPreparationState.answered ||
          state == CompanySessionPreparationState.unanswered) &&
          (question == null || question.trim().isEmpty)) ||
        (state == CompanySessionPreparationState.answered &&
          (answer == null || answer.trim().isEmpty))) {
      throw const FormatException('Incomplete performer booking details');
    }
    return CompanySessionPerformerDetails(
      orderId: id,
      buyerDisplayName: text('buyer_display_name'),
      telephone: telephone,
      question: question,
      answer: answer,
      preparationState: state,
      contactAvailable: contactAvailable,
    );
  }
}


List<String> _sellerActions(Map data) =>
    List<String>.unmodifiable((data['actions'] as List).cast<String>());

class SellerSessionVariant {
  const SellerSessionVariant({
    required this.revisionId,
    required this.durationMinutes,
    required this.priceOre,
  });
  factory SellerSessionVariant.fromJson(Map data) => SellerSessionVariant(
    revisionId: data['revision_id'] as String,
    durationMinutes: data['duration_minutes'] as int,
    priceOre: data['price_ore'] as int,
  );
  final String revisionId;
  final int durationMinutes, priceOre;
}

class SellerSessionWindow {
  const SellerSessionWindow({
    required this.id,
    required this.startsAt,
    required this.endsAt,
    required this.startMinutes,
    required this.actions,
  });
  factory SellerSessionWindow.fromJson(Map data) => SellerSessionWindow(
    id: data['id'] as String,
    startsAt: DateTime.parse(data['starts_at'] as String).toUtc(),
    endsAt: DateTime.parse(data['ends_at'] as String).toUtc(),
    startMinutes: (data['start_minutes'] as List?)?.cast<int>(),
    actions: _sellerActions(data),
  );
  final String id;
  final DateTime startsAt, endsAt;
  final List<int>? startMinutes;
  final List<String> actions;
  Map<String, dynamic> get editorData => {
    'id': id,
    'starts_at': startsAt.toIso8601String(),
    'ends_at': endsAt.toIso8601String(),
    'start_minutes': startMinutes,
  };
}

class SellerSessionBreak {
  const SellerSessionBreak({
    required this.id,
    required this.startsAt,
    required this.endsAt,
    required this.actions,
  });
  factory SellerSessionBreak.fromJson(Map data) => SellerSessionBreak(
    id: data['id'] as String,
    startsAt: DateTime.parse(data['starts_at'] as String).toUtc(),
    endsAt: DateTime.parse(data['ends_at'] as String).toUtc(),
    actions: _sellerActions(data),
  );
  final String id;
  final DateTime startsAt, endsAt;
  final List<String> actions;
  Map<String, dynamic> get editorData => {
    'id': id,
    'starts_at': startsAt.toIso8601String(),
    'ends_at': endsAt.toIso8601String(),
  };
}

class SellerSessionOffer {
  const SellerSessionOffer({
    required this.offerId,
    required this.revisionId,
    required this.title,
    required this.noticeMinutes,
    required this.variants,
    required this.windows,
    required this.actions,
    this.familyId,
    this.familyTitle,
    this.categoryId,
    this.categoryName,
  });
  factory SellerSessionOffer.fromJson(Map data) => SellerSessionOffer(
    offerId: data['offer_id'] as String,
    revisionId: data['revision_id'] as String,
    title: data['title'] as String,
    noticeMinutes: data['notice_minutes'] as int,
    familyId: data['family_id'] as String?,
    familyTitle: data['family_title'] as String?,
    categoryId: data['category_id'] as String?,
    categoryName: data['category_name'] as String?,
    variants: List.unmodifiable(
      (data['variants'] as List).cast<Map>().map(SellerSessionVariant.fromJson),
    ),
    windows: List.unmodifiable(
      (data['windows'] as List).cast<Map>().map(SellerSessionWindow.fromJson),
    ),
    actions: _sellerActions(data),
  );
  final String offerId, revisionId, title;
  final int noticeMinutes;
  final String? familyId, familyTitle, categoryId, categoryName;
  final List<SellerSessionVariant> variants;
  final List<SellerSessionWindow> windows;
  final List<String> actions;
}

class SellerSessionSchedule {
  const SellerSessionSchedule({
    required this.today,
    required this.offers,
    required this.breaks,
    required this.actions,
    required this.texts,
  });
  final DateTime today;
  final List<SellerSessionOffer> offers;
  final List<SellerSessionBreak> breaks;
  final List<String> actions;
  final Map<String, String> texts;
}

class SellerSessionOption {
  const SellerSessionOption({
    required this.offerId,
    required this.revisionId,
    required this.windowId,
    required this.title,
    required this.startsAt,
    required this.endsAt,
    required this.durationMinutes,
    required this.priceOre,
    required this.actions,
    this.displayName,
    this.familyTitle,
    this.categoryName,
  });
  factory SellerSessionOption.fromJson(Map data) => SellerSessionOption(
    offerId: data['offer_id'] as String,
    revisionId: data['revision_id'] as String,
    windowId: data['window_id'] as String,
    title: data['title'] as String,
    startsAt: DateTime.parse(data['starts_at'] as String).toUtc(),
    endsAt: DateTime.parse(data['ends_at'] as String).toUtc(),
    durationMinutes: data['duration_minutes'] as int,
    priceOre: data['price_ore'] as int,
    displayName: data['display_name'] as String?,
    familyTitle: data['family_title'] as String?,
    categoryName: data['category_name'] as String?,
    actions: _sellerActions(data),
  );
  final String offerId, revisionId, windowId, title;
  final DateTime startsAt, endsAt;
  final int durationMinutes, priceOre;
  final String? displayName, familyTitle, categoryName;
  final List<String> actions;
  String get selectionKey =>
      [revisionId, windowId, startsAt.toIso8601String()].join('/');
}


class SellerSessionOptions {
  const SellerSessionOptions({
    required this.today,
    required this.selectedDay,
    required this.lastDay,
    required this.items,
    required this.texts,
  });
  final DateTime today, selectedDay, lastDay;
  final List<SellerSessionOption> items;
  final Map<String, String> texts;
}

class TeacherSessionRepository {
  const TeacherSessionRepository(this.client);
  final Dio client;


  Future<SellerSessionSchedule> sellerSchedule() async {
    final reply = await _request('GET', ApiPaths.sellerScheduling);
    final data = reply['data'] as Map;
    final date = DateTime.parse(data['stockholm_today'] as String);
    return SellerSessionSchedule(
      today: DateTime.utc(date.year, date.month, date.day),
      offers: List.unmodifiable(
        (data['own_offers'] as List).cast<Map>().map(SellerSessionOffer.fromJson),
      ),
      breaks: List.unmodifiable(
        (data['own_breaks'] as List).cast<Map>().map(SellerSessionBreak.fromJson),
      ),
      actions: _sellerActions(data),
      texts: _texts(reply),
    );
  }

  Future<SellerSessionOptions> sellerOpenOptions({String? day}) async {
    final reply = await _request(
      'GET', ApiPaths.sellerSchedulingOpen,
      query: day == null ? null : {'day': day},
    );
    final data = reply['data'] as Map;
    DateTime civil(String key) {
      final value = DateTime.parse(data[key] as String);
      return DateTime.utc(value.year, value.month, value.day);
    }
    return SellerSessionOptions(
      today: civil('stockholm_today'),
      selectedDay: civil('selected_day'),
      lastDay: civil('last_day'),
      items: List.unmodifiable(
        (data['options'] as List).cast<Map>().map(SellerSessionOption.fromJson),
      ),
      texts: _texts(reply),
    );
  }

  Future<void> saveSellerOffer(
    Map<String, dynamic> body, {
    String? offerId,
  }) async {
    await _request(
      'POST',
      offerId == null
          ? ApiPaths.sellerSchedulingOffers
          : ApiPaths.sellerSchedulingOffer(offerId, 'edit'),
      body: body,
    );
  }

  Future<Map<String, dynamic>> previewSellerAvailability(
    String offerId,
    Map<String, dynamic> body,
  ) async {
    final reply = await _request(
      'POST',
      ApiPaths.sellerSchedulingOffer(offerId, 'availability/preview'),
      body: body,
    );
    return Map<String, dynamic>.from(reply['data'] as Map);
  }

  Future<void> saveSellerAvailability(
    String offerId,
    Map<String, dynamic> body,
  ) async {
    await _request(
      'POST', ApiPaths.sellerSchedulingOffer(offerId, 'availability'), body: body,
    );
  }

  Future<void> withdrawSellerWindow(
    String windowId, {
    required String requestId,
  }) async {
    await _request(
      'POST', ApiPaths.sellerSchedulingWindow(windowId),
      body: {'request_id': requestId},
    );
  }

  Future<void> saveSellerBreak(
    Map<String, dynamic> body, {
    String? breakId,
  }) async {
    await _request(
      'POST',
      breakId == null
          ? ApiPaths.sellerSchedulingBreaks
          : ApiPaths.sellerSchedulingBreak(breakId, 'edit'),
      body: body,
    );
  }

  Future<void> withdrawSellerBreak(
    String breakId, {
    required String requestId,
  }) async {
    await _request(
      'POST', ApiPaths.sellerSchedulingBreak(breakId, 'withdraw'),
      body: {'request_id': requestId},
    );
  }

  Future<void> removeSellerOffer(
    SellerSessionOffer offer, {
    required String requestId,
  }) async {
    await _request(
      'POST', ApiPaths.sellerSchedulingOffer(offer.offerId, 'remove'),
      body: {
        'request_id': requestId,
        'expected_revision_id': offer.revisionId,
      },
    );
  }

  Future<void> reserveSellerOption(
    SellerSessionOption option, {
    required String requestId,
  }) async {
    await _request(
      'POST', ApiPaths.sellerSchedulingReservations,
      body: {
        'request_id': requestId,
        'revision_id': option.revisionId,
        'window_id': option.windowId,
        'starts_at': option.startsAt.toUtc().toIso8601String(),
      },
    );
  }

  Future<Map<String, dynamic>> companyCalendar() async {
    final response = await client.get<Map<String, dynamic>>('/api/company-sessions');
    return response.data!;
  }

  Future<CompanySessionPerformerDetails> companyPerformerDetails(String orderId) async {
    final encoded = Uri.encodeComponent(orderId);
    final response = await client.get<Map<String, dynamic>>(
      '/api/company-sessions/orders/$encoded/performer-details',
    );
    final details = CompanySessionPerformerDetails.fromJson(response.data!);
    if (details.orderId != orderId) {
      throw const FormatException('Performer booking identity mismatch');
    }
    return details;
  }

  Future<Map<String, dynamic>> companyPreparation(String orderId) async {
    final response = await client.get<Map<String, dynamic>>(
      '/api/company-sessions/orders/$orderId/preparation',
    );
    return response.data!;
  }

  Future<String> companyContact(String orderId) async {
    final response = await client.get<Map<String, dynamic>>('/api/company-sessions/orders/$orderId/contact');
    return response.data!['telephone'] as String;
  }

  Future<Map<String, dynamic>> companyCommand(String path, Map<String, dynamic> body) async {
    final response = await client.post<Map<String, dynamic>>('/api/company-sessions/$path', data: body);
    return response.data!;
  }


  Future<Map<String, Object?>> _request(
    String method,
    String path, {
    Object? body,
    Map<String, dynamic>? query,
  }) async {
    try {
      final response = await client.request<Object?>(
        path,
        data: body,
        queryParameters: query,
        options: Options(
          method: method,
          headers: kApiDarkSurfaceReadHeaders,
        ),
      );
      final data = response.data;
      if (data is! Map) throw StateError('Invalid teacher session reply');
      return Map<String, Object?>.from(data);
    } on DioException catch (error) {
      final status = error.response?.statusCode;
      if (status == 410) throw const TeacherSessionsDark();
      final body = error.response?.data;
      final detail = body is Map ? body['detail'] : null;
      if (detail is Map && detail['code'] is String) {
        throw TeacherSessionRefusal(
          detail['code'] as String,
          (detail['message'] as String?) ?? '',
          status,
        );
      }
      rethrow;
    }
  }

  static Map<String, String> _texts(Map<String, Object?> reply) => {
    for (final e in ((reply['texts'] as Map?) ?? const {}).entries)
      '${e.key}': '${e.value}',
  };

  static DateTime _time(Object? value) => DateTime.parse('$value').toLocal();

  Future<TeacherSessionPage<CalendarEntry>> calendar() async {
    final reply = await _request('GET', ApiPaths.marketplaceCalendar);
    final rows = ((reply['data'] as Map)['entries'] as List).cast<Map>();
    return TeacherSessionPage([
      for (final e in rows)
        CalendarEntry(
          kind: '${e['kind']}',
          role: '${e['role']}',
          state: '${e['state']}',
          ref: '${e['ref']}',
          title: '${e['title']}',
          startsAt: _time(e['starts_at']),
          endsAt: _time(e['ends_at']),
          durationMinutes: e['duration_minutes'] as int,
          priceOre: e['price_ore'] as int?,
          providerName: e['provider_name'] as String?,
          requirement: '${e['requirement']}',
          conflicts: e['conflicts'] == true,
        ),
    ], _texts(reply));
  }

  Future<TeacherSessionPage<OpenSlot>> openSlots() async {
    final reply = await _request('GET', ApiPaths.teacherSessionsOpen);
    final slots = ((reply['data'] as Map)['slots'] as List).cast<Map>();
    return TeacherSessionPage([
      for (final s in slots)
        OpenSlot(
          slotId: '${s['slot_id']}',
          title: '${s['title']}',
          teacherName: s['display_name'] as String?,
          familyTitle: s['family_title'] as String?,
          categoryName: s['category_name'] as String?,
          startsAt: _time(s['starts_at']),
          endsAt: _time(s['ends_at']),
          durationMinutes: s['duration_minutes'] as int,
          priceOre: s['price_ore'] as int,
        ),
    ], _texts(reply));
  }

  Future<TeacherSessionPage<TeacherBooking>> bookings({
    bool sold = false,
  }) async {
    final reply = await _request(
      'GET',
      sold ? ApiPaths.teacherBookingsSold : ApiPaths.teacherBookingsMine,
    );
    final rows = ((reply['data'] as Map)['bookings'] as List).cast<Map>();
    return TeacherSessionPage([
      for (final b in rows)
        TeacherBooking(
          reservationId: '${b['reservation_id']}',
          state: '${b['state']}',
          title: '${b['title']}',
          startsAt: _time(b['starts_at']),
          priceOre: b['price_ore'] as int?,
          expiresAt: b['expires_at'] == null ? null : _time(b['expires_at']),
          refundedOre: b['refunded_ore'] as int?,
          sellerName: b['seller_name'] as String?,
          sellerStatus: b['seller_status'] as String?,
          buyerTermsVersion: b['buyer_terms_version'] as String?,
        ),
    ], _texts(reply));
  }

  Future<TeacherSessionPage<TeacherOffer>> myOffers() async {
    final reply = await _request('GET', ApiPaths.teacherSessionsMine);
    final offers = ((reply['data'] as Map)['offers'] as List).cast<Map>();
    return TeacherSessionPage([
      for (final o in offers)
        TeacherOffer(
          sessionId: '${o['session_id']}',
          title: '${o['title']}',
          durationMinutes: o['duration_minutes'] as int,
          priceOre: o['price_ore'] as int,
          familyTitle: o['family_title'] as String?,
          categoryName: o['category_name'] as String?,
          slots: [
            for (final s in (o['slots'] as List).cast<Map>())
              TeacherSlot(
                slotId: '${s['slot_id']}',
                startsAt: _time(s['starts_at']),
                endsAt: _time(s['ends_at']),
                state: '${s['state']}',
              ),
          ],
        ),
    ], _texts(reply));
  }

  Future<void> createOffer({
    required String title,
    required int durationMinutes,
    required int priceOre,
    required List<DateTime> starts,
    String? familyId,
    String? categoryName,
  }) async {
    await _request(
      'POST',
      ApiPaths.teacherSessions,
      body: {
        'title': title,
        'duration_minutes': durationMinutes,
        'price_ore': priceOre,
        'starts': [for (final s in starts) s.toUtc().toIso8601String()],
        if (familyId != null) 'family_id': familyId,
        if (categoryName != null) 'category_name': categoryName,
      },
    );
  }

  Future<(BookingMoney, Map<String, String>)> bookingMoney(String ref) async {
    final reply = await _request('GET', ApiPaths.sessionBooking(ref));
    return (BookingMoney.fromJson(reply['data'] as Map), _texts(reply));
  }

  Future<BookingMoney> bookingCommand(
    String ref,
    String action, {
    required String commandId,
    String? reason,
    String? note,
  }) async {
    final route = bookingMoneyCommands[action];
    if (route == null) throw ArgumentError.value(action, 'action');
    final reply = await _request(
      'POST',
      ApiPaths.sessionBookingCommand(ref, route),
      body: {
        'command_id': commandId,
        if (reason != null) 'reason': reason,
        if (note != null && note.trim().isNotEmpty) 'note': note.trim(),
      },
    );
    return BookingMoney.fromJson(reply['data'] as Map);
  }

  Future<TeacherSessionPage<BookingMoney>> moneyCases() async {
    final reply = await _request('GET', ApiPaths.operatorSessionMoneyCases);
    final data = reply['data'] as Map;
    final cases = (data['cases'] as List).cast<Map>();
    final exhausted = (data['exhausted'] as List? ?? const []).cast<Map>();
    return TeacherSessionPage([
      for (final c in cases) BookingMoney.fromJson(c),
      for (final e in exhausted)
        BookingMoney.fromJson({...e, 'kind': 'exhausted', 'state': e['queue']}),
    ], _texts(reply));
  }

  Future<void> writeOffDebt(String ref, {required String commandId}) async {
    await _request(
      'POST',
      ApiPaths.operatorSessionMoneyWriteOff(ref),
      body: {'command_id': commandId},
    );
  }

  Future<TeacherSessionPage<FeeInvoice>> feeInvoices() async {
    final reply = await _request('GET', ApiPaths.sessionMoneyFeeInvoices);
    final rows = ((reply['data'] as Map)['invoices'] as List).cast<Map>();
    return TeacherSessionPage([
      for (final r in rows) FeeInvoice.fromJson(r),
    ], _texts(reply));
  }

  Future<(Map<String, Map<String, int>>, List<SellerDebt>, Map<String, String>)>
  statement(String month) async {
    final reply = await _request('GET', ApiPaths.sessionMoneyStatement(month));
    final data = reply['data'] as Map;
    return (
      {
        for (final key in const [
          'sales',
          'refunds',
          'transfers',
          'reversals',
          'fees',
        ])
          key: {
            for (final e in (data[key] as Map).entries)
              '${e.key}': (e.value as num).toInt(),
          },
      },
      [
        for (final d in (data['debts'] as List? ?? const []).cast<Map>())
          SellerDebt.fromJson(d),
      ],
      _texts(reply),
    );
  }

  Future<void> rerunOperation(
    String ref,
    String operation,
    String actionRef, {
    required String commandId,
  }) async {
    await _request(
      'POST',
      ApiPaths.operatorSessionMoneyRerun(ref),
      body: {
        'command_id': commandId,
        'operation': operation,
        'action_ref': actionRef.trim(),
      },
    );
  }

  Future<(BookingMoney, Map<String, String>)> reviewBooking(String ref) async {
    final reply = await _request(
      'GET',
      ApiPaths.operatorSessionMoneyBooking(ref.trim()),
    );
    return (
      BookingMoney.fromJson({
        ...(reply['data'] as Map),
        'kind': 'error_recovery',
      }),
      _texts(reply),
    );
  }

  Future<BookingMoney> recoverError(
    String ref,
    String errorReason, {
    required String commandId,
  }) async {
    final reply = await _request(
      'POST',
      ApiPaths.operatorSessionMoneyErrorRecovery(ref),
      body: {'command_id': commandId, 'error_reason': errorReason},
    );
    return BookingMoney.fromJson(reply['data'] as Map);
  }

  Future<BookingMoney> decideCase(
    String ref,
    String outcome, {
    required String commandId,
  }) async {
    final reply = await _request(
      'POST',
      ApiPaths.operatorSessionMoneyDecision(ref),
      body: {'command_id': commandId, 'outcome': outcome},
    );
    return BookingMoney.fromJson(reply['data'] as Map);
  }

  Future<(String?, List<SellerFamily>)> sellerFamilies() async {
    final reply = await _request('GET', ApiPaths.teacherSellerFamilies);
    final data = reply['data'] as Map;
    return (
      data['basis'] as String?,
      [
        for (final f in (data['families'] as List).cast<Map>())
          SellerFamily(familyId: '${f['family_id']}', title: '${f['title']}'),
      ],
    );
  }

  Future<void> withdraw(String slotId) =>
      _request('POST', ApiPaths.teacherSlotWithdrawals(slotId));

  Future<void> reserve(String slotId) =>
      _request('POST', ApiPaths.teacherSlotReservations(slotId));

  Future<void> release(String reservationId) =>
      _request('POST', ApiPaths.teacherReservationReleases(reservationId));

  static SessionTerms _terms(Map data) {
    final acceptance = data['acceptance'];
    return SessionTerms(
      versionRef: '${data['version_ref']}',
      documentSha256: '${data['document_sha256']}',
      text: '${data['text']}',
      accepted: data['accepted'] == true,
      acceptedStatus: acceptance is Map ? '${acceptance['status']}' : null,
      acceptedAt: acceptance is Map ? _time(acceptance['accepted_at']) : null,
      traderFields: [
        for (final f in ((data['trader_fields'] as List?) ?? const [])) '$f',
      ],
    );
  }

  Future<(SessionTerms, Map<String, String>)> sellerTerms() async {
    final reply = await _request('GET', ApiPaths.teacherSellerTerms);
    return (_terms(reply['data'] as Map), _texts(reply));
  }

  Future<SessionTerms> acceptSellerTerms({
    required SessionTerms shown,
    required String status,
    Map<String, String>? identity,
    required String commandId,
  }) async {
    final reply = await _request(
      'POST',
      ApiPaths.teacherSellerTermsAcceptances,
      body: {
        'version_ref': shown.versionRef,
        'document_sha256': shown.documentSha256,
        'status': status,
        if (identity != null) 'identity': identity,
        'command_id': commandId,
      },
    );
    return _terms(reply['data'] as Map);
  }

  Future<(SessionTerms, Map<String, String>)> buyerTerms() async {
    final reply = await _request('GET', ApiPaths.teacherBuyerTerms);
    return (_terms(reply['data'] as Map), _texts(reply));
  }

  Future<String?> startCheckout(
    String reservationId, {
    required SessionTerms terms,
    required String commandId,
  }) async {
    final reply = await _request(
      'POST',
      ApiPaths.teacherReservationCheckouts(reservationId),
      body: {
        'version_ref': terms.versionRef,
        'document_sha256': terms.documentSha256,
        'command_id': commandId,
      },
    );
    final data = reply['data'];
    final url = data is Map ? data['checkout_url'] : null;
    return url is String && url.startsWith('https://') ? url : null;
  }
}
