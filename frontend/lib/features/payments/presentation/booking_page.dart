import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'booking_checkout_link.dart';
export 'booking_checkout_link.dart' show bookingCheckoutLauncher, formatKr;
import 'package:uuid/uuid.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import '../data/teacher_session_providers.dart';
import '../data/teacher_session_repository.dart';
import 'booking_money_sheet.dart';
import 'company_session_calendar.dart';
import 'seller_session_editor.dart';
import 'seller_directory.dart';
import 'seller_listing_choice.dart';
import '../data/seller_directory_repository.dart';
import 'company_session_availability.dart';
import 'company_session_entry.dart';
import 'package:intl/date_symbol_data_local.dart';
import 'package:intl/intl.dart';
import 'package:go_router/go_router.dart';
import 'settlement_view.dart';

class BookingPage extends ConsumerStatefulWidget {
  const BookingPage({super.key, this.checkoutOutcome, this.companyOnly = false, this.orderId});
  final bool companyOnly;
  final String? orderId;

  final String? checkoutOutcome;

  @override
  ConsumerState<BookingPage> createState() => _BookingPageState();
}

const bookingDarkNotice = 'Bokningar är inte öppna ännu.';

const bookingSettleInterval = Duration(seconds: 3);
const bookingSettleReads = 10;
const _unsettledBookingStates = {
  'waiting_payment',
  'payment_verified',
  'payment_processing',
};
const _myBookingsTab = 2;

DateTime Function() bookingClock = DateTime.now;

String formatLeft(Duration left) {
  final s = left.isNegative ? 0 : left.inSeconds;
  return '${(s ~/ 60).toString().padLeft(2, '0')}:${(s % 60).toString().padLeft(2, '0')}';
}

String formatWhen(DateTime t) {
  String two(int n) => n.toString().padLeft(2, '0');
  return '${t.year}-${two(t.month)}-${two(t.day)} ${two(t.hour)}:${two(t.minute)}';
}

class _BookingPageState extends ConsumerState<BookingPage> {
  bool _loading = true, _dark = false, _failed = false, _teacher = false;

  bool _closed = false;
  Map<String, String> _t = const {};
  List<CalendarEntry> _calendar = const [];
  List<TeacherBooking> _mine = const [], _sold = const [];
  List<TeacherOffer> _offers = const [];
  SellerSessionSchedule? _schedule;
  bool _scheduleUnavailable = false;
  bool _sellerBusy = false;
  int _accountGeneration = 0, _loadGeneration = 0;
  DialogRoute<dynamic>? _sellerDialog;
  final _sellerAttempts = <String, String>{};

  Future<T?> _privateSellerDialog<T>(WidgetBuilder builder) async {
    final route = DialogRoute<T>(context: context, builder: builder);
    _sellerDialog = route;
    try {
      return await Navigator.of(context, rootNavigator: true).push<T>(route);
    } finally {
      if (identical(_sellerDialog, route)) _sellerDialog = null;
    }
  }

  void _closeSellerDialog() {
    final route = _sellerDialog;
    _sellerDialog = null;
    if (route != null) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (route.isActive) route.navigator?.removeRoute(route);
      });
    }
  }

  bool _sameSellerAccount(int generation, TeacherSessionRepository repo) =>
      mounted && generation == _accountGeneration &&
      identical(repo, ref.read(teacherSessionRepositoryProvider));

  SessionTerms? _sellerTerms;
  String? _sellerBasis;
  List<SellerFamily> _sellerFamilies = const [];
  List<BookingMoney>? _cases; // only for a reviewer the server admits
  Map<String, String> _caseTexts = const {};
  String? _notice;
  Timer? _tick;
  bool _reloading = false;

  bool get _fromCheckout =>
      const {'return', 'cancel'}.contains(widget.checkoutOutcome);

  @override
  void initState() {
    super.initState();
    if (widget.companyOnly) return;
    _tick = Timer.periodic(const Duration(seconds: 1), (_) => _onTick());
    Future.microtask(() async {
      if (!mounted) return;
      final account = _accountGeneration;
      final repo = ref.read(teacherSessionRepositoryProvider);
      await _load();
      if (widget.checkoutOutcome == 'return' && _sameSellerAccount(account, repo))
        await _settleAfterCheckout(account, repo);
    });
  }

  Future<void> _settleAfterCheckout(
    int account,
    TeacherSessionRepository repo,
  ) async {
    for (var read = 0; read < bookingSettleReads; read++) {
      if (!_sameSellerAccount(account, repo) || _dark || _closed || _failed) return;
      if (!_mine.any((b) => _unsettledBookingStates.contains(b.state))) return;
      await Future<void>.delayed(bookingSettleInterval);
      if (!_sameSellerAccount(account, repo)) return;
      try {
        final mine = await repo.bookings();
        if (!_sameSellerAccount(account, repo)) return;
        setState(() => _mine = mine.items);
      } catch (_) {
        return; // the list already shown stands; a reload reads it again
      }
    }
  }

  @override
  void dispose() {
    _tick?.cancel();
    _closeSellerDialog();
    super.dispose();
  }

  final _readAtExpiry = <String>{};

  void _onTick() {
    if (!mounted || _loading || _reloading) return;
    final waiting = _mine
        .where((b) => b.state == 'waiting_payment' && b.expiresAt != null)
        .toList();
    if (waiting.isEmpty) return;
    final ran = waiting
        .where((b) => !b.expiresAt!.isAfter(bookingClock()))
        .map((b) => b.reservationId)
        .where((id) => !_readAtExpiry.contains(id))
        .toList();
    if (ran.isNotEmpty) {
      _readAtExpiry.addAll(ran);
      final account = _accountGeneration;
      final repo = ref.read(teacherSessionRepositoryProvider);
      _reloading = true;
      _load(quiet: true).whenComplete(() {
        if (_sameSellerAccount(account, repo)) _reloading = false;
      });
    } else if (_t['label.time_left'] != null) {
      setState(() {});
    }
  }

  Future<void> _load({bool quiet = false}) async {
    if (!mounted) return;
    final generation = ++_loadGeneration;
    final account = _accountGeneration;
    setState(() {
      if (!quiet) _loading = true;
      _failed = false;
    });
    final repo = ref.read(teacherSessionRepositoryProvider);
    try {
      await initializeDateFormatting('sv');
      final calendar = await repo.calendar();
      final mine = await repo.bookings();
      var teacher = false;
      var offers = const <TeacherOffer>[];
      var sold = const <TeacherBooking>[];
      SessionTerms? sellerTerms;
      String? sellerBasis;
      var sellerFamilies = const <SellerFamily>[];
      SellerSessionSchedule? schedule;
      var scheduleUnavailable = false;
      Map<String, String> texts = {
        ...calendar.texts,
        ...mine.texts,
      };
      try {
        final o = await repo.myOffers();
        final s = await repo.bookings(sold: true);
        teacher = true;
        offers = o.items;
        sold = s.items;
        texts = {...texts, ...o.texts, ...s.texts};
        try {
          (sellerBasis, sellerFamilies) = await repo.sellerFamilies();
        } on TeacherSessionRefusal {
          sellerBasis = null;
        }
        try {
          schedule = await repo.sellerSchedule();
          texts = {...texts, ...schedule.texts};
        } catch (_) {
          scheduleUnavailable = true;
        }
        try {
          final (terms, termsTexts) = await repo.sellerTerms();
          sellerTerms = terms;
          texts = {...texts, ...termsTexts};
        } on TeacherSessionRefusal {
          sellerTerms = null;
        }
      } on TeacherSessionRefusal catch (e) {
        if (e.code != 'not_found') rethrow;
      }
      List<BookingMoney>? cases;
      var caseTexts = const <String, String>{};
      try {
        if (!ref.read(bookingCaseQueueAskedProvider)) {
          throw StateError('not asked');
        }
        final c = await repo.moneyCases();
        cases = c.items;
        caseTexts = c.texts;
      } catch (_) {
        cases = null;
      }
      if (!_sameSellerAccount(account, repo) || generation != _loadGeneration) return;
      setState(() {
        _schedule = schedule;
        _scheduleUnavailable = scheduleUnavailable;
        _cases = cases;
        _caseTexts = caseTexts;
        _calendar = calendar.items;
        _mine = mine.items;
        _teacher = teacher;
        _offers = offers;
        _sold = sold;
        _sellerTerms = sellerTerms;
        _sellerBasis = sellerBasis;
        _sellerFamilies = sellerFamilies;
        _t = texts;
        _dark = false;
        _closed = false;
        _loading = false;
      });
    } on TeacherSessionsDark {
      if (!_sameSellerAccount(account, repo) || generation != _loadGeneration) return;
      setState(() {
        _closed = true;
        _loading = false;
      });
    } catch (_) {
      if (!_sameSellerAccount(account, repo) || generation != _loadGeneration) return;
      setState(() {
        _failed = true;
        _loading = false;
      });
    }
  }

  Future<void> _act(Future<void> Function() call) async {
    setState(() => _notice = null);
    try {
      await call();
    } on TeacherSessionRefusal catch (e) {
      if (mounted) setState(() => _notice = e.message);
    } on TeacherSessionsDark {
      if (mounted) setState(() => _dark = true);
      return;
    }
    await _load(quiet: true);
  }

  String _label(String key) => _t[key] ?? '';

  @override
  Widget build(BuildContext context) {
    ref.listen(teacherSessionRepositoryProvider, (previous, next) {
      if (identical(previous, next) || widget.companyOnly) return;
      _accountGeneration++;
      _loadGeneration++;
      _closeSellerDialog();
      setState(() {
        _schedule = null;
        _scheduleUnavailable = false;
        _offers = const [];
        _mine = const [];
        _sold = const [];
        _calendar = const [];
        _sellerBasis = null;
        _sellerFamilies = const [];
        _sellerTerms = null;
        _cases = null;
        _t = const {};
        _notice = null;
        _teacher = false;
        _sellerBusy = false;
        _reloading = false;
        _sellerAttempts.clear();
        _readAtExpiry.clear();
        _dark = false;
        _closed = false;
      });
      _load();
    });
    if (widget.companyOnly || _closed) {
      return AppScaffold(
        title: 'Bokningar',
        useBasePage: false,
        maxContentWidth: 1200,
        contentPadding: EdgeInsets.zero,
        body: CompanySessionCalendar(
          orderId: widget.orderId,
          checkoutCancelled: widget.orderId != null &&
              GoRouterState.of(context).uri.queryParameters['avbruten'] == '1',
        ),
      );
    }
    if (_loading) {
      return const AppScaffold(
        title: 'Bokningar',
        body: Center(child: CircularProgressIndicator()),
      );
    }
    if (_dark || _failed) {
      return AppScaffold(
        title: 'Bokningar',
        body: Center(
          child: Padding(
            padding: const EdgeInsets.all(24),
            child: Column(mainAxisSize: MainAxisSize.min, children: [
              Text(_dark ? bookingDarkNotice : 'Bokningarna kunde inte hämtas.', textAlign: TextAlign.center),
              TextButton(onPressed: () => context.push('/booking?vy=bolag'), child: const Text('Sessioner med Demo')),
            ]),
          ),
        ),
      );
    }
    final tabs = <(String, Widget)>[
      (_label('calendar.title'), _calendarList()),
      (_label('tab.open'), SellerDirectory(tabIndex: 1, onReserve: _reserveDirectoryOption)),
      (
        _label('tab.mine'),
        _bookingList(_mine, 'empty.mine', cancellable: true),
      ),
      if (_teacher) (_label('tab.offers'), _offerList()),
      if (_teacher) (_label('tab.sold'), _bookingList(_sold, 'empty.sold')),
      if (_teacher)
        (
          _t['tab.settlement'] ?? 'Avräkning',
          const SettlementView(darkNotice: bookingDarkNotice),
        ),
      if (_cases != null)
        (
          _caseTexts['tab.cases'] ?? '',
          Column(
            children: [
              ErrorRecoveryPanel(
                texts: _caseTexts,
                onRecorded: () => _load(quiet: true),
              ),
              Expanded(
                child: MoneyCaseList(
                  cases: _cases!,
                  texts: _caseTexts,
                  onDecided: (id, outcome) => _act(
                    () => outcome == 'write_off_debt'
                        ? ref
                              .read(teacherSessionRepositoryProvider)
                              .writeOffDebt(id, commandId: const Uuid().v4())
                        : ref
                              .read(teacherSessionRepositoryProvider)
                              .decideCase(
                                id,
                                outcome,
                                commandId: const Uuid().v4(),
                              ),
                  ),
                  onRerun: (id, operation, note) => _act(
                    () => ref
                        .read(teacherSessionRepositoryProvider)
                        .rerunOperation(
                          id,
                          operation,
                          note,
                          commandId: const Uuid().v4(),
                        ),
                  ),
                ),
              ),
            ],
          ),
        ),
      ('Sessioner med Demo', const CompanySessionCalendar()),
    ];
    return DefaultTabController(
      length: tabs.length,
      initialIndex: _fromCheckout ? _myBookingsTab : 0,
      child: AppScaffold(
        title: _t['page.title'] ?? 'Bokningar',
        body: Column(
          children: [
            TabBar(
              isScrollable: true,
              tabs: [for (final t in tabs) Tab(text: t.$1)],
            ),
            if (_notice != null)
              Padding(
                padding: const EdgeInsets.all(12),
                child: Text(_notice!, key: const Key('booking-notice')),
              ),
            Expanded(child: TabBarView(children: [for (final t in tabs) t.$2])),
          ],
        ),
      ),
    );
  }

  Widget _empty(String key) => Center(child: Text(_label(key)));

  Widget _calendarList() {
    if (_calendar.isEmpty) return _empty('empty');
    final days = <String, List<CalendarEntry>>{};
    for (final e in _calendar) {
      days
          .putIfAbsent(formatWhen(e.startsAt).substring(0, 10), () => [])
          .add(e);
    }
    return ListView(
      children: [
        for (final day in days.entries) ...[
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 12, 16, 4),
            child: Text(day.key, style: Theme.of(context).textTheme.titleSmall),
          ),
          for (final e in day.value)
            ListTile(
              key: Key('cal-${e.kind}-${e.ref}'),
              leading: Chip(
                key: Key('cal-kind-${e.ref}'),
                label: Text(_label('kind.${e.kind}')),
              ),
              title: Text(
                '${formatWhen(e.startsAt).substring(11)} · ${e.title} · ${e.durationMinutes} min'
                '${e.priceOre == null ? '' : ' · ${formatKr(e.priceOre!)}'}',
              ),
              subtitle: Text(
                [
                  _label('role.${e.role}'),
                  _label('state.${e.state}'),
                  _label('requirement.${e.requirement}'),
                  if (e.conflicts) _label('flag.conflicts'),
                ].where((t) => t.isNotEmpty).join(' · '),
              ),
            ),
        ],
      ],
    );
  }


  Widget _schedulingUnavailable(String key) => ListTile(
    key: ValueKey(key),
    leading: const Icon(Icons.info_outline),
    title: Text(_label('error.scheduling_unavailable')),
    trailing: TextButton(
      onPressed: _sellerBusy ? null : () async {
        final repo = ref.read(teacherSessionRepositoryProvider);
        final account = _accountGeneration;
        setState(() => _sellerBusy = true);
        await _load(quiet: true);
        if (_sameSellerAccount(account, repo))
          setState(() => _sellerBusy = false);
      },
      child: Text(_label('scheduling.retry')),
    ),
  );

  Future<void> _reserveDirectoryOption(
    SellerDirectoryOption option,
    String requestId,
  ) async {
    final account = _accountGeneration;
    final repo = ref.read(teacherSessionRepositoryProvider);
    if (option.source == 'scheduled') {
      await repo.reserveSellerOption(option.scheduledOption, requestId: requestId);
    } else {
      await repo.reserve(option.slotId!);
    }
    if (_sameSellerAccount(account, repo)) await _load(quiet: true);
  }

  Widget _bookingList(
    List<TeacherBooking> rows,
    String emptyKey, {
    bool cancellable = false,
  }) {
    if (rows.isEmpty) return _empty(emptyKey);
    return ListView(
      children: [
        for (final b in rows)
          ListTile(
            key: Key('booking-${b.reservationId}'),
            title: Text('${b.title} · ${formatWhen(b.startsAt)}'),
            subtitle: Text(
              [
                _label('booking.${b.state}'),
                if (b.priceOre != null) formatKr(b.priceOre!),
                if (b.expiresAt != null)
                  '${_label('label.waiting_until')} ${formatWhen(b.expiresAt!)}',
                if (b.state == 'waiting_payment' &&
                    b.expiresAt != null &&
                    _t['label.time_left'] != null)
                  _t['label.time_left']!.replaceAll(
                    '{left}',
                    formatLeft(b.expiresAt!.difference(bookingClock())),
                  ),
                if (b.refundedOre != null)
                  '${_label('label.refunded')} ${formatKr(b.refundedOre!)}',
              ].join(' · '),
            ),
            trailing: _paidStates.contains(b.state)
                ? TextButton(
                    key: Key('manage-${b.reservationId}'),
                    onPressed: () => _manage(b),
                    child: Text(_label('action.manage')),
                  )
                : cancellable && b.state == 'waiting_payment'
                ? Wrap(
                    spacing: 8,
                    children: [
                      FilledButton(
                        key: Key('pay-${b.reservationId}'),
                        onPressed: () => _payWithTerms(b),
                        child: Text(_label('action.pay')),
                      ),
                      TextButton(
                        key: Key('cancel-${b.reservationId}'),
                        onPressed: () => _act(
                          () => ref
                              .read(teacherSessionRepositoryProvider)
                              .release(b.reservationId),
                        ),
                        child: Text(_label('action.cancel')),
                      ),
                    ],
                  )
                : null,
          ),
      ],
    );
  }

  static const _paidStates = {'booked', 'payment_verified', 'refunded'};

  Future<void> _manage(TeacherBooking b) async {
    setState(() => _notice = null);
    final message = await showBookingMoney(
      context,
      ref,
      b.reservationId,
      darkNotice: bookingDarkNotice,
    );
    if (!mounted) return;
    await _load(quiet: true);
    if (message != null && mounted) setState(() => _notice = message);
  }

  String _fill(String key, Map<String, String> values) {
    var out = _label(key);
    values.forEach((k, v) => out = out.replaceAll('{$k}', v));
    return out;
  }

  Widget _sellerTermsTile() {
    final terms = _sellerTerms;
    if (terms == null) return const SizedBox.shrink();
    final accepted = terms.accepted && terms.acceptedAt != null;
    return ListTile(
      key: const Key('seller-terms-status'),
      title: Text(_label('terms.seller.title')),
      subtitle: Text(
        accepted
            ? _fill('terms.seller.accepted', {
                'version': terms.versionRef,
                'date': formatWhen(terms.acceptedAt!).substring(0, 10),
              })
            : _label('terms.seller.needed'),
      ),
      trailing: accepted
          ? null
          : FilledButton(
              key: const Key('seller-terms-open'),
              onPressed: () => _acceptSellerTerms(terms),
              child: Text(_label('terms.seller.submit')),
            ),
    );
  }

  Future<void> _acceptSellerTerms(SessionTerms terms) async {
    if (_sellerDialog != null) return;
    final account = _accountGeneration;
    final repo = ref.read(teacherSessionRepositoryProvider);
    var status = 'private_person';
    var ticked = false;
    final fields = {
      for (final f in terms.traderFields) f: TextEditingController(),
    };
    final ok = await _privateSellerDialog<bool>(
      (context) => StatefulBuilder(
        builder: (context, setLocal) => AlertDialog(
          title: Text(_label('terms.seller.title')),
          content: SizedBox(
            width: 560,
            child: SingleChildScrollView(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(_label('terms.seller.intro')),
                  const SizedBox(height: 12),
                  Container(
                    key: const Key('seller-terms-text'),
                    height: 280,
                    padding: const EdgeInsets.all(8),
                    decoration: BoxDecoration(
                      border: Border.all(color: Theme.of(context).dividerColor),
                    ),
                    child: SingleChildScrollView(
                      child: SelectableText(terms.text),
                    ),
                  ),
                  const SizedBox(height: 12),
                  Text(_label('terms.seller.status')),
                  RadioGroup<String>(
                    groupValue: status,
                    onChanged: (v) => setLocal(() => status = v ?? status),
                    child: Column(
                      children: [
                        for (final option in const ['private_person', 'trader'])
                          RadioListTile<String>(
                            key: Key('seller-status-$option'),
                            value: option,
                            title: Text(_label('terms.seller.status.$option')),
                          ),
                      ],
                    ),
                  ),
                  if (status == 'trader')
                    for (final f in fields.entries)
                      TextField(
                        key: Key('seller-trader-${f.key}'),
                        controller: f.value,
                        decoration: InputDecoration(
                          labelText: _label('terms.seller.field.${f.key}'),
                        ),
                      ),
                  CheckboxListTile(
                    key: const Key('seller-terms-accept'),
                    value: ticked,
                    controlAffinity: ListTileControlAffinity.leading,
                    title: Text(
                      _fill('terms.seller.accept', {
                        'version': terms.versionRef,
                      }),
                    ),
                    onChanged: (v) => setLocal(() => ticked = v ?? false),
                  ),
                ],
              ),
            ),
          ),
          actions: [
            FilledButton(
              key: const Key('seller-terms-submit'),
              onPressed: ticked
                  ? () {
                      if (_sameSellerAccount(account, repo)) {
                        Navigator.of(context).pop(true);
                      }
                    }
                  : null,
              child: Text(_label('terms.seller.submit')),
            ),
          ],
        ),
      ),
    );
    if (ok != true || !_sameSellerAccount(account, repo)) return;
    setState(() => _notice = null);
    try {
      await repo.acceptSellerTerms(
        shown: terms,
        status: status,
        identity: status == 'trader'
            ? {for (final f in fields.entries) f.key: f.value.text.trim()}
            : null,
        commandId: const Uuid().v4(),
      );
    } on TeacherSessionRefusal catch (error) {
      if (!_sameSellerAccount(account, repo)) return;
      setState(() => _notice = error.message);
    } on TeacherSessionsDark {
      if (_sameSellerAccount(account, repo)) setState(() => _dark = true);
      return;
    }
    if (_sameSellerAccount(account, repo)) await _load(quiet: true);
  }

  Future<void> _payWithTerms(TeacherBooking b) async {
    setState(() => _notice = null);
    final repo = ref.read(teacherSessionRepositoryProvider);
    final SessionTerms terms;
    try {
      final (loaded, texts) = await repo.buyerTerms();
      terms = loaded;
      if (mounted) setState(() => _t = {..._t, ...texts});
    } on TeacherSessionRefusal catch (e) {
      if (mounted) setState(() => _notice = e.message);
      return;
    } on TeacherSessionsDark {
      if (mounted) setState(() => _dark = true);
      return;
    }
    if (!mounted) return;
    var showText = false;
    final ok = await showDialog<bool>(
      context: context,
      builder: (context) => StatefulBuilder(
        builder: (context, setLocal) => AlertDialog(
          title: Text(_label('terms.buyer.title')),
          content: SizedBox(
            width: 560,
            child: SingleChildScrollView(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    '${b.title} · ${formatWhen(b.startsAt)}'
                    '${b.priceOre == null ? '' : ' · ${formatKr(b.priceOre!)}'}',
                  ),
                  const SizedBox(height: 8),
                  Text(
                    key: const Key('buyer-terms-notice'),
                    _fill('terms.buyer.notice', {
                      'version': terms.versionRef,
                      'seller': b.sellerName ?? '',
                      'status': _label(
                        'terms.buyer.status.${b.sellerStatus ?? ''}',
                      ),
                    }),
                  ),
                  TextButton(
                    key: const Key('buyer-terms-open'),
                    onPressed: () => setLocal(() => showText = !showText),
                    child: Text(_label('terms.buyer.open')),
                  ),
                  if (showText)
                    Container(
                      key: const Key('buyer-terms-text'),
                      height: 280,
                      padding: const EdgeInsets.all(8),
                      decoration: BoxDecoration(
                        border: Border.all(
                          color: Theme.of(context).dividerColor,
                        ),
                      ),
                      child: SingleChildScrollView(
                        child: SelectableText(terms.text),
                      ),
                    ),
                ],
              ),
            ),
          ),
          actions: [
            FilledButton(
              key: const Key('buyer-terms-pay'),
              onPressed: () => Navigator.of(context).pop(true),
              child: Text(_label('action.pay_terms')),
            ),
          ],
        ),
      ),
    );
    if (ok != true) return;
    await _act(() async {
      final url = await repo.startCheckout(
        b.reservationId,
        terms: terms,
        commandId: const Uuid().v4(),
      );
      if (url != null) await bookingCheckoutLauncher(url);
    });
  }


  String _swedishRange(DateTime start, DateTime end) =>
      '${DateFormat('EEE d MMM yyyy', 'sv').format(sessionSwedishTime(start))} '
      '${sessionClock(start)}–${sessionClock(end)} · ${_label('scheduling.swedish_time')}';

  Future<void> _sellerWrite(
    String key,
    Future<void> Function(TeacherSessionRepository, String) write,
  ) async {
    if (_sellerBusy) return;
    final repo = ref.read(teacherSessionRepositoryProvider);
    final account = _accountGeneration;
    final request = _sellerAttempts.putIfAbsent(key, () => const Uuid().v4());
    setState(() {
      _sellerBusy = true;
      _notice = null;
    });
    try {
      await write(repo, request);
      if (!_sameSellerAccount(account, repo)) return;
      _sellerAttempts.remove(key);
      setState(() => _notice = _label('scheduling.done'));
      await _load(quiet: true);
    } on TeacherSessionRefusal catch (e) {
      if (_sameSellerAccount(account, repo)) setState(() => _notice = e.message);
    } on TeacherSessionsDark {
      if (_sameSellerAccount(account, repo)) setState(() => _dark = true);
    } catch (_) {
      if (_sameSellerAccount(account, repo)) {
        setState(() => _notice = _label('scheduling.command_failed'));
      }
    } finally {
      if (_sameSellerAccount(account, repo)) setState(() => _sellerBusy = false);
    }
  }

  Widget _offerList() {
    final schedule = _schedule;
    return ListView(
      children: [
        const SellerListingChoicePanel(),
        _sellerTermsTile(),
        if (_sellerBasis == 'pro')
          ListTile(title: Text(_label('seller.pro.intro'))),
        if (_sellerBasis == null)
          ListTile(title: Text(_label('seller.none'))),
        if (_scheduleUnavailable)
          _schedulingUnavailable('seller-own-unavailable'),
        if (schedule != null)
          Padding(
            padding: const EdgeInsets.all(12),
            child: Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                if (schedule.actions.contains('create_offer'))
                  FilledButton(
                    key: const Key('create-offer'),
                    onPressed: _sellerBusy ? null : () => _createOffer(),
                    child: Text(_label('scheduling.create')),
                  ),
                if (schedule.actions.contains('add_break'))
                  OutlinedButton(
                    key: const Key('seller-add-break'),
                    onPressed: _sellerBusy ? null : () => _editAvailability(),
                    child: Text(_label('scheduling.break_scope')),
                  ),
              ],
            ),
          ),
        if (!_scheduleUnavailable && _offers.isEmpty && (schedule?.offers.isEmpty ?? true))
          Padding(
            padding: const EdgeInsets.all(16),
            child: Text(_label('scheduling.empty')),
          ),
        for (final offer in schedule?.offers ?? const <SellerSessionOffer>[])
          Card(
            key: ValueKey('seller-offer-${offer.offerId}'),
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Text(offer.title, style: Theme.of(context).textTheme.titleLarge),
                  if ((offer.categoryName ?? offer.familyTitle) != null)
                    Text((offer.categoryName ?? offer.familyTitle)!),
                  for (final variant in offer.variants)
                    Text('${variant.durationMinutes} min · ${formatKr(variant.priceOre)}'),
                  Text(_label('scheduling.notice_summary')
                      .replaceAll('{minutes}', offer.noticeMinutes.toString())),
                  Wrap(
                    spacing: 8,
                    children: [
                      if (offer.actions.contains('edit'))
                        TextButton(
                          onPressed: _sellerBusy ? null : () => _createOffer(offer),
                          child: Text(_label('scheduling.edit')),
                        ),
                      if (offer.actions.contains('add_availability'))
                        TextButton(
                          key: ValueKey('seller-add-window-${offer.offerId}'),
                          onPressed: _sellerBusy ? null : () => _editAvailability(offer: offer),
                          child: Text(_label('scheduling.add_availability')),
                        ),
                      if (offer.actions.contains('remove'))
                        TextButton(
                          onPressed: _sellerBusy ? null : () => _removeOffer(offer),
                          child: Text(_label('scheduling.remove')),
                        ),
                    ],
                  ),
                  for (final window in offer.windows)
                    ListTile(
                      key: ValueKey('seller-window-${window.id}'),
                      contentPadding: EdgeInsets.zero,
                      title: Text(_swedishRange(window.startsAt, window.endsAt)),
                      subtitle: Wrap(
                        spacing: 8,
                        children: [
                          if (window.actions.contains('edit'))
                            TextButton(
                              onPressed: _sellerBusy ? null : () =>
                                  _editAvailability(offer: offer, window: window),
                              child: Text(_label('scheduling.edit_availability')),
                            ),
                          if (window.actions.contains('withdraw'))
                            TextButton(
                              onPressed: _sellerBusy ? null : () => _sellerWrite(
                                'window/${window.id}',
                                (repo, request) => repo.withdrawSellerWindow(
                                  window.id, requestId: request,
                                ),
                              ),
                              child: Text(_label('scheduling.withdraw_availability')),
                            ),
                        ],
                      ),
                    ),
                ],
              ),
            ),
          ),
        for (final pause in schedule?.breaks ?? const <SellerSessionBreak>[])
          ListTile(
            key: ValueKey('seller-break-${pause.id}'),
            leading: const Icon(Icons.free_breakfast_outlined),
            title: Text(_label('scheduling.pause')),
            subtitle: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(_swedishRange(pause.startsAt, pause.endsAt)),
                Wrap(
                  spacing: 8,
                  children: [
                    if (pause.actions.contains('edit'))
                      TextButton(
                        onPressed: _sellerBusy ? null : () =>
                            _editAvailability(pause: pause),
                        child: Text(_label('scheduling.edit_break')),
                      ),
                    if (pause.actions.contains('withdraw'))
                      TextButton(
                        onPressed: _sellerBusy ? null : () => _sellerWrite(
                          'break/${pause.id}',
                          (repo, request) => repo.withdrawSellerBreak(
                            pause.id, requestId: request,
                          ),
                        ),
                        child: Text(_label('scheduling.withdraw_break')),
                      ),
                  ],
                ),
              ],
            ),
          ),
        for (final o in _offers) ...[
          ListTile(
            title: Text(o.title),
            subtitle: Text(
              '${(o.categoryName ?? o.familyTitle) == null ? '' : '${o.categoryName ?? o.familyTitle} · '}${o.durationMinutes} min · ${formatKr(o.priceOre)}',
            ),
          ),
          for (final s in o.slots)
            ListTile(
              dense: true,
              title: Text(formatWhen(s.startsAt)),
              subtitle: Text(_label('state.${s.state}')),
              trailing: s.state == 'open'
                  ? TextButton(
                      key: Key('withdraw-${s.slotId}'),
                      onPressed: () => _act(
                        () => ref.read(teacherSessionRepositoryProvider).withdraw(s.slotId),
                      ),
                      child: Text(_label('action.withdraw')),
                    )
                  : null,
            ),
        ],
      ],
    );
  }

  Future<void> _createOffer([SellerSessionOffer? offer]) async {
    final basis = _sellerBasis;
    if (basis == null || _sellerBusy) return;
    final repo = ref.read(teacherSessionRepositoryProvider);
    final account = _accountGeneration;
    final changed = await _privateSellerDialog<bool>(
      (_) => SellerSessionEditor(
        basis: basis,
        existing: offer,
        families: _sellerFamilies,
        categories: [
          ..._offers.map((o) => o.categoryName).whereType<String>(),
          ...?_schedule?.offers.map((o) => o.categoryName).whereType<String>(),
        ].toSet(),
        texts: _t,
        save: (body) async {
          if (!_sameSellerAccount(account, repo))
            return _label('scheduling.account_changed');
          try {
            await repo.saveSellerOffer(body, offerId: offer?.offerId);
          } on TeacherSessionRefusal catch (e) {
            return e.message;
          } on TeacherSessionsDark {
            return bookingDarkNotice;
          } catch (_) {
            return _label('scheduling.failed');
          }
          if (!_sameSellerAccount(account, repo))
            return _label('scheduling.account_changed');
          return null;
        },
      ),
    );
    if (changed == true && _sameSellerAccount(account, repo)) {
      await _load(quiet: true);
    }
  }

  Future<void> _editAvailability({
    SellerSessionOffer? offer,
    SellerSessionWindow? window,
    SellerSessionBreak? pause,
  }) async {
    final schedule = _schedule;
    if (schedule == null || _sellerBusy) return;
    final repo = ref.read(teacherSessionRepositoryProvider);
    final account = _accountGeneration;
    final duration = offer == null ? 1 :
        offer.variants.map((v) => v.durationMinutes).reduce((a, b) => a < b ? a : b);
    Map<String, dynamic> body(Map<String, dynamic> value) => {
      ...value,
      if (offer != null) 'expected_revision_id': offer.revisionId,
    };
    final saved = await _privateSellerDialog<AvailabilityResult>(
      (_) => AvailabilityEditor(
        today: schedule.today,
        duration: duration,
        title: offer?.title,
        isBreak: offer == null,
        existing: window?.editorData ?? pause?.editorData,
        preview: offer == null || !offer.actions.contains('preview_availability')
            ? null
            : (value) {
                if (!_sameSellerAccount(account, repo))
                  throw StateError('Seller account changed');
                return repo.previewSellerAvailability(offer.offerId, body(value));
              },
        save: (value) async {
          if (!_sameSellerAccount(account, repo))
            return _label('scheduling.account_changed');
          try {
            if (offer == null) {
              await repo.saveSellerBreak(body(value), breakId: pause?.id);
            } else {
              await repo.saveSellerAvailability(offer.offerId, body(value));
            }
          } on TeacherSessionRefusal catch (e) {
            return e.message;
          } on TeacherSessionsDark {
            return bookingDarkNotice;
          } catch (_) {
            return _label('scheduling.command_failed');
          }
          if (!_sameSellerAccount(account, repo))
            return _label('scheduling.account_changed');
          return null;
        },
      ),
    );
    if (saved != null && _sameSellerAccount(account, repo))
      await _load(quiet: true);
  }

  Future<void> _removeOffer(SellerSessionOffer offer) async {
    final repo = ref.read(teacherSessionRepositoryProvider);
    final account = _accountGeneration;
    final yes = await _privateSellerDialog<bool>(
      (context) => AlertDialog(
        title: Text(_label('scheduling.remove_confirm')),
        content: Text(_label('scheduling.remove_info')),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: Text(_label('scheduling.keep')),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: Text(_label('scheduling.remove')),
          ),
        ],
      ),
    );
    if (yes == true && _sameSellerAccount(account, repo)) {
      await _sellerWrite(
        'remove/${offer.offerId}/${offer.revisionId}',
        (repo, request) => repo.removeSellerOffer(offer, requestId: request),
      );
    }
  }
}
