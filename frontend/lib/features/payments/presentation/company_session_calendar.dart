import 'dart:async';
import 'dart:convert';
import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/date_symbol_data_local.dart';
import 'package:intl/intl.dart';
import 'package:uuid/uuid.dart';

import '../data/teacher_session_providers.dart';
import 'session_category_field.dart';
import 'company_session_availability.dart';
import 'company_checkout_return.dart';
import 'company_session_picker.dart';
import 'company_session_checkout_dialog.dart';
import 'company_session_provider_bookings.dart';
import 'company_session_entry.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/shared/navigation/main_menu_destination.dart';
import 'package:url_launcher/url_launcher.dart';
import 'package:go_router/go_router.dart';
import 'booking_checkout_link.dart' show bookingCheckoutLauncher, formatKr;

part 'company_session_planner.dart';

class CompanySessionCalendar extends ConsumerStatefulWidget {
  const CompanySessionCalendar({
    super.key,
    this.orderId,
    this.checkoutCancelled = false,
  });
  final String? orderId;
  final bool checkoutCancelled;
  @override
  ConsumerState<CompanySessionCalendar> createState() =>
      _CompanyCalendarState();
}

typedef _Row = Map<String, dynamic>;
typedef _DraftResult = ({_Row body, bool chooseTimes});

class _CompanyCalendarState extends ConsumerState<CompanySessionCalendar>
    with WidgetsBindingObserver {
  _Row? view;
  String? notice;
  bool busy = false;
  final attempts = <String, String>{};
  static const refreshInterval = Duration(seconds: 2);
  Timer? retry;
  bool currentRoute = false;
  bool foreground = true;
  bool loading = false;
  int consecutiveFailures = 0;
  String? returnedCancel;
  String? snapshot;
  bool get watching => foreground && currentRoute;

  int generation = 0;

  int accountGeneration = 0;
  DialogRoute<dynamic>? activeDialog;

  Future<T?> privateDialog<T>({required WidgetBuilder builder}) async {
    final route = DialogRoute<T>(context: context, builder: builder);
    activeDialog = route;
    try {
      return await Navigator.of(context, rootNavigator: true).push<T>(route);
    } finally {
      if (identical(activeDialog, route)) activeDialog = null;
    }
  }

  void closePrivateDialog() {
    final route = activeDialog;
    activeDialog = null;
    if (route != null) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (route.isActive) route.navigator?.removeRoute(route);
      });
    }
  }

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    returnedCancel = cancelledCompanyCheckout(
      widget.orderId,
      cancelled: widget.checkoutCancelled,
    );
    final state = WidgetsBinding.instance.lifecycleState;
    foreground = state == null || _isVisible(state);
  }

  static bool _isVisible(AppLifecycleState state) =>
      state == AppLifecycleState.resumed || state == AppLifecycleState.inactive;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final current = ModalRoute.isCurrentOf(context) ?? true;
    if (currentRoute != current) {
      currentRoute = current;
      visibilityChanged();
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    final visible = _isVisible(state);
    if (visible != foreground) {
      foreground = visible;
      visibilityChanged();
    }
  }

  void visibilityChanged() {
    retry?.cancel();
    if (watching && !loading && !busy) {
      unawaited(load());
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    retry?.cancel();
    closePrivateDialog();
    super.dispose();
  }

  Future<void> load() async {
    retry?.cancel();
    final current = ++generation;
    loading = true;
    final repo = ref.read(teacherSessionRepositoryProvider);
    try {
      await initializeDateFormatting('sv');
      var response = await repo.companyCalendar();
      if (!mounted || current != generation) return;
      final cancelled = returnedCancel;
      if (cancelled != null && cancelled == widget.orderId) {
        final booking = (response['bookings'] as List? ?? [])
            .cast<_Row>()
            .where((b) => b['order_id'] == cancelled && b['providing'] != true)
            .firstOrNull;
        if (booking != null) {
          returnedCancel = null;
          if (booking['state'] == 'reserved' && booking['resume'] != null) {
            try {
              final result = await repo.companyCommand(
                'orders/$cancelled/actions',
                {'action': 'release', 'request_id': const Uuid().v4()},
              );
              if (!mounted || current != generation) return;
              forgetCompanyCheckout(cancelled);
              setState(() => notice = result['message'] as String);
            } on DioException catch (error) {
              if (!mounted || current != generation) return;
              final body = error.response?.data;
              setState(
                () => notice = body is Map && body['detail'] is String
                    ? body['detail'] as String
                    : 'Vi kunde inte kontrollera betalningen. Se din reservation under Mina bokningar.',
              );
            }
            if (!mounted || current != generation) return;
            response = await repo.companyCalendar();
          } else {
            forgetCompanyCheckout(cancelled);
          }
        }
      }
      if (!mounted || current != generation) return;
      final nextSnapshot = jsonEncode(response);
      if (snapshot != nextSnapshot || consecutiveFailures > 0) {
        setState(() {
          view = response;
          snapshot = nextSnapshot;
          consecutiveFailures = 0;
        });
      }
    } catch (error) {
      if (!mounted || current != generation) return;
      final status = error is DioException ? error.response?.statusCode : null;
      setState(() {
        consecutiveFailures++;
        if (status == 401 || status == 403) {
          closePrivateDialog();
          view = null;
          snapshot = null;
        }
      });
    } finally {
      if (mounted && current == generation) {
        loading = false;
        if (watching) {
          if (consecutiveFailures > 0) {
            final multiplier = 1 << (consecutiveFailures - 1).clamp(0, 4);
            retry = Timer(refreshInterval * multiplier, load);
          } else {
            retry = Timer(refreshInterval, load);
          }
        }
      }
    }
  }

  Future<void> act(Future<void> Function() action) async {
    if (busy) return;
    retry?.cancel();
    generation++;
    final account = accountGeneration;
    setState(() {
      busy = true;
      notice = null;
    });
    try {
      await action();
    } on DioException catch (e) {
      final data = e.response?.data;
      final detail = data is Map ? data['detail'] : null;
      if (mounted && account == accountGeneration)
        setState(
          () => notice = detail is String && e.response?.statusCode != 401
              ? detail
              : 'Begäran kunde inte slutföras. Öppna samma bokning igen.',
        );
    } catch (_) {
      if (mounted && account == accountGeneration)
        setState(() => notice = 'Åtgärden kunde inte slutföras. Försök igen.');
    } finally {
      if (mounted && account == accountGeneration) {
        await load();
        if (mounted && account == accountGeneration)
          setState(() => busy = false);
      }
    }
  }

  String when(_Row slot) {
    final start = DateTime.parse(slot['starts_at']);
    return "${DateFormat('d MMMM yyyy', 'sv').format(sessionSwedishTime(start))} kl. ${sessionClock(start)}";
  }

  Widget offer(_Row slot) => ListTile(
    contentPadding: EdgeInsets.zero,
    title: Text(slot['title']),
    subtitle: Text(
      '${slot['category_name'] == null ? '' : "${slot['category_name']} · "}${when(slot)}\n${slot['duration_minutes']} min · ${formatKr(slot['price_ore'])}\n${slot['description']}\n${slot['delivery_method']}',
    ),
  );

  Future<void> order(_Row slot, {_Row? resume}) async {
    final account = accountGeneration;
    final terms = view!['terms'] as Map;
    String telephone = '';
    String? preparationAnswer;
    bool? bookingSms;
    bool early = resume?['early_start'] == true;
    if (resume == null) {
      final details = await privateDialog<BookingDetails>(
        builder: (_) => CompanySessionCheckoutDialog(
          slot: slot,
          terms: terms['text'] as String,
          smsAvailable: view?['booking_sms_available'] == true,
        ),
      );
      if (details == null || !mounted || account != accountGeneration) return;
      telephone = details.telephone;
      early = details.earlyStart;
      bookingSms = details.bookingSms;
      preparationAnswer = details.preparationAnswer;
    }
    await act(() async {
      final id =
          resume?['request_id'] ??
          attempts.putIfAbsent(
            slot['slot_id'] ?? "${slot['window_id']}/${slot['starts_at']}",
            () => const Uuid().v4(),
          );
      final result = await ref
          .read(teacherSessionRepositoryProvider)
          .companyCommand('checkout', {
            'request_id': id,
            if (slot['slot_id'] != null) 'slot_id': slot['slot_id'],
            if (slot['window_id'] != null) ...{
              'window_id': slot['window_id'],
              'starts_at': slot['starts_at'],
            },
            'revision_id': slot['revision_id'],
            'price_ore': slot['price_ore'],
            'terms_version': resume?['terms_version'] ?? terms['version'],
            'terms_digest': resume?['terms_digest'] ?? terms['digest'],
            'early_start': early,
            if (resume == null) 'telephone': telephone,
            if (resume == null && preparationAnswer != null)
              'preparation_answer': preparationAnswer,
            if (bookingSms != null) 'booking_sms': bookingSms,
          });
      if (!mounted || account != accountGeneration) return;
      final url = result['checkout_url'];
      if (url is! String) return;
      final orderId = result['order_id'] as String;
      attempts.removeWhere((_, value) => value == id);
      if (!await openCompanyCheckout(orderId, url, bookingCheckoutLauncher) &&
          mounted &&
          account == accountGeneration)
        setState(
          () => notice =
              'Kassan kunde inte öppnas. Fortsätt från din reservation.',
        );
    });
  }

  Future<void> draft([_Row? existing]) async {
    final repo = ref.read(teacherSessionRepositoryProvider);
    final account = accountGeneration;
    final data = await privateDialog<_DraftResult>(
      builder: (_) => _Draft(
        (view?['categories'] as List? ?? [])
            .map((c) => c['name'] as String)
            .toList(),
        existing,
      ),
    );
    if (data == null || !mounted || account != accountGeneration) return;
    String? revision;
    await act(() async {
      final result = await repo.companyCommand(
        existing == null ? 'offers' : "offers/${existing['revision_id']}/edit",
        data.body,
      );
      revision = result['revision_id'] as String?;
      if (mounted && account == accountGeneration) {
        setState(
          () => notice = existing == null
              ? 'Utkastet är sparat.'
              : 'Ändringarna är sparade. Publicera sessionen när du är redo.',
        );
      }
    });
    if (!data.chooseTimes ||
        revision == null ||
        !mounted ||
        account != accountGeneration) {
      return;
    }
    final offers = (view?['own_offers'] as List? ?? []).cast<_Row>();
    final offer = offers.where((o) => o['revision_id'] == revision).firstOrNull;
    if (offer != null && offer['test_artifact'] != true)
      await editWindow(offer);
  }

  Future<void> removeOffer(_Row item) async {
    final account = accountGeneration;
    final yes = await privateDialog<bool>(
      builder: (ctx) => AlertDialog(
        title: Text('Ta bort ${item['title']}?'),
        content: const Text(
          'Sessionen försvinner från ditt utbud. Bokade samtal och pågående betalningar behåller sin tid och sitt pris.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: const Text('Behåll sessionen'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Ta bort sessionen'),
          ),
        ],
      ),
    );
    if (yes != true || !mounted || account != accountGeneration) return;
    await act(() async {
      await ref
          .read(teacherSessionRepositoryProvider)
          .companyCommand("offers/${item['revision_id']}/remove", {});
      if (mounted && account == accountGeneration)
        setState(() => notice = 'Sessionen har tagits bort från ditt utbud.');
    });
  }

  bool mayPublish(_Row item) =>
      item['test_artifact'] != true &&
      item['sale_approved'] == true &&
      (item['published_at'] == null || item['price_bound'] == false);

  Future<void> publishOffer(_Row item) async {
    final account = accountGeneration;
    await act(() async {
      await ref
          .read(teacherSessionRepositoryProvider)
          .companyCommand("offers/${item['revision_id']}/publish", {});
      if (mounted && account == accountGeneration) {
        setState(() => notice = 'Erbjudandet är publicerat.');
      }
    });
  }

  String lengthPrices(_Row item) {
    final variants = (item['variants'] as List? ?? [item]).cast<_Row>();
    return variants
        .map(
          (v) => "${v['duration_minutes']} min · ${formatKr(v['price_ore'])}",
        )
        .join(' / ');
  }

  Future<void> editWindow([
    _Row? item,
    _Row? existing,
    List<_Row> services = const [],
    DateTime? initialTime,
  ]) async {
    final generation = accountGeneration;
    final day = DateTime.parse("${view!['stockholm_today']}T00:00:00Z");
    final repo = ref.read(teacherSessionRepositoryProvider);
    final saved = await privateDialog<AvailabilityResult>(
      builder: (_) => AvailabilityEditor(
        today: day,
        duration: item?['duration_minutes'] ?? 1,
        title: item?['title'],
        existing: existing,
        initialTime: initialTime,
        services: services,
        preview: services.isNotEmpty
            ? (data) => repo.companyCommand('passes/preview', data)
            : item == null
            ? null
            : (data) => repo.companyCommand(
                "offers/${item['revision_id']}/availability/preview",
                data,
              ),
        canPublish: item != null && mayPublish(item),
        publicationInfo: item == null
            ? null
            : "${lengthPrices(item)}${item['sales_grant_id'] != null ? ' inklusive 25 % moms' : ''}. Du publicerar för Exempelbolag AB.",
        isBreak: item == null && services.isEmpty,
        save: (data) async {
          if (!mounted || generation != accountGeneration)
            return 'Öppna kalendern igen.';
          try {
            await repo.companyCommand(
              services.isNotEmpty
                  ? "passes"
                  : item == null
                  ? (existing == null
                        ? "breaks"
                        : "breaks/${existing['id']}/edit")
                  : "offers/${item['revision_id']}/availability",
              data,
            );
            return null;
          } on DioException catch (e) {
            final body = e.response?.data;
            if (body is Map && body['detail'] is String)
              return body['detail'] as String;
          } catch (_) {
            return 'Intervallet kunde inte sparas. Försök igen.';
          }
          return 'Intervallet kunde inte sparas. Försök igen.';
        },
      ),
    );
    if (saved == null || !mounted || generation != accountGeneration) return;
    if (saved == AvailabilityResult.publish && item != null) {
      await publishOffer(item);
    } else {
      setState(
        () => notice = services.isNotEmpty
            ? 'Passet är sparat.'
            : item == null
            ? 'Pausen är sparad.'
            : 'Tillgängligheten är sparad.',
      );
      await load();
    }
  }

  Future<void> openWebCalendar(String? revision, DateTime? start) async {
    final calendar = Uri.parse(MainMenuDestination.booking.location);
    final target = calendar.replace(
      queryParameters: {
        ...calendar.queryParameters,
        if (revision != null && start != null) ...{
          'erbjudande': revision,
          'start': start.toUtc().toIso8601String(),
        },
      },
    );
    final url = environmentBoundFrontendRouteUri(
      frontendBaseUrl: ref.read(appConfigProvider).frontendBaseUrl,
      routePath: target.toString(),
    );
    try {
      if (url != null &&
          await launchUrl(url, mode: LaunchMode.externalApplication))
        return;
    } catch (_) {
    }
    if (mounted) setState(() => notice = 'Webbkalendern kunde inte öppnas.');
  }

  Future<void> contractAction(_Row booking, String action, String label) async {
    final account = accountGeneration;
    String name = '';
    final withdrawing = action == 'withdraw';
    final ok = await privateDialog<bool>(
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, update) => AlertDialog(
          title: Text(label),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                Text(
                  'Det här gäller ${booking['offer']['title']}, ${when(booking['offer'])}.',
                ),
                if (withdrawing) ...[
                  Text("Order ${booking['order_id']}"),
                  TextField(
                    decoration: const InputDecoration(labelText: 'Ditt namn'),
                    maxLength: 160,
                    onChanged: (value) => update(() => name = value.trim()),
                  ),
                  Text(
                    "Jag vill få mottagningsbeviset via e-post till ${booking['withdrawal_email']}.",
                  ),
                ],
              ],
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx, false),
              child: const Text('Tillbaka'),
            ),
            FilledButton(
              onPressed: withdrawing && name.isEmpty
                  ? null
                  : () => Navigator.pop(ctx, true),
              child: Text(
                withdrawing ? 'Bekräfta att jag frånträder avtalet' : label,
              ),
            ),
          ],
        ),
      ),
    );
    if (ok != true || !mounted || account != accountGeneration) return;
    final commandId = attempts.putIfAbsent(
      '${booking['order_id']}/$action',
      () => const Uuid().v4(),
    );
    await act(() async {
      final result = await ref
          .read(teacherSessionRepositoryProvider)
          .companyCommand('orders/${booking['order_id']}/actions', {
            'request_id': commandId,
            'action': action,
            if (withdrawing) ...{
              'withdrawal_name': name,
              'receipt_email': booking['withdrawal_email'],
              'confirm_withdrawal': true,
            },
            if (action == 'performed')
              'minutes': booking['offer']['duration_minutes'],
          });
      if (mounted && account == accountGeneration)
        setState(() => notice = result['message'] as String);
    });
  }

  Future<void> preparation(_Row booking) => act(() async {
    final repo = ref.read(teacherSessionRepositoryProvider);
    final id = booking['order_id'] as String;
    final details = await repo.companyPreparation(id);
    if (!mounted ||
        !identical(repo, ref.read(teacherSessionRepositoryProvider))) {
      return;
    }
    final canEdit = details['can_edit'] == true;
    final original = details['answer'] as String? ?? '';
    var answer = original;
    final replacement = await privateDialog<String>(
      builder: (ctx) => AlertDialog(
        title: const Text('Inför sessionen'),
        scrollable: true,
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(details['question'] as String),
            const SizedBox(height: 12),
            if (canEdit)
              TextFormField(
                initialValue: original,
                maxLength: 1000,
                minLines: 2,
                maxLines: 5,
                decoration: const InputDecoration(
                  labelText: 'Ditt svar (frivilligt)',
                  helperText:
                      'Demo kan läsa ditt svar inför samtalet. Undvik känsliga personuppgifter.',
                  helperMaxLines: 3,
                ),
                onChanged: (value) => answer = value.trim(),
              )
            else
              Text(original.isEmpty ? 'Inget svar har lämnats.' : original),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text('Stäng'),
          ),
          if (canEdit && original.isNotEmpty)
            TextButton(
              onPressed: () => Navigator.pop(ctx, ''),
              child: const Text('Radera svar'),
            ),
          if (canEdit)
            FilledButton(
              onPressed: () => Navigator.pop(ctx, answer),
              child: const Text('Spara svar'),
            ),
        ],
      ),
    );
    if (replacement == null ||
        !mounted ||
        !identical(repo, ref.read(teacherSessionRepositoryProvider))) {
      return;
    }
    await repo.companyCommand('orders/$id/preparation', {
      'answer': replacement,
    });
    if (mounted &&
        identical(repo, ref.read(teacherSessionRepositoryProvider))) {
      setState(
        () => notice = replacement.isEmpty
            ? 'Svaret har raderats.'
            : 'Ditt svar har sparats.',
      );
    }
  });

  Future<void> providerBooking(_Row booking) async {
    if (busy) {
      return;
    }
    final repo = ref.read(teacherSessionRepositoryProvider);
    final account = accountGeneration;
    final canAct = view?['can_manage'] == true &&
        booking['cancelled'] != true && booking['performed'] != true;
    final action = await privateDialog<String>(
      builder: (ctx) => AlertDialog(
        title: const Text('Kundbokning'),
        scrollable: true,
        content: SizedBox(
          width: 560,
          child: CompanySessionProviderBookingDetails(
            booking: booking,
            accountIdentity: repo,
            loadDetails: repo.companyPerformerDetails,
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text('Stäng'),
          ),
          if (canAct) ...[
            TextButton(
              onPressed: () => Navigator.pop(ctx, 'performer_cancel'),
              child: const Text('Ställ in sessionen'),
            ),
            TextButton(
              onPressed: () => Navigator.pop(ctx, 'performed'),
              child: const Text('Bekräfta genomförd session'),
            ),
          ],
        ],
      ),
    );
    if (action == null || !mounted || account != accountGeneration ||
        !identical(repo, ref.read(teacherSessionRepositoryProvider))) {
      return;
    }
    await contractAction(
      booking,
      action,
      action == 'performed' ? 'Bekräfta genomförd session' : 'Ställ in sessionen',
    );
  }

  Future<void> contact(_Row booking) => act(() async {
    final repo = ref.read(teacherSessionRepositoryProvider);
    final id = booking['order_id'] as String;
    final number = await repo.companyContact(id);
    if (!mounted ||
        !identical(repo, ref.read(teacherSessionRepositoryProvider)))
      return;
    final buyer = booking['providing'] != true;
    String edited = number;
    final replacement = await privateDialog<String>(
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, update) => AlertDialog(
          title: Text(buyer ? 'Telefonnummer för bokningen' : 'Ring kunden'),
          content: buyer
              ? BookingTelephoneField(
                  initialValue: number,
                  onChanged: (v) => update(() => edited = v),
                )
              : SelectableText(number),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx),
              child: const Text('Stäng'),
            ),
            if (buyer)
              FilledButton(
                onPressed: bookingTelephone(edited) != null
                    ? () => Navigator.pop(ctx, bookingTelephone(edited))
                    : null,
                child: const Text('Spara telefonnummer'),
              ),
          ],
        ),
      ),
    );
    if (replacement != null &&
        mounted &&
        identical(repo, ref.read(teacherSessionRepositoryProvider))) {
      await repo.companyCommand('orders/$id/contact', {
        'telephone': replacement,
      });
    }
  });

  Future<void> selectPlannerTime(
    DateTime time,
    List<_PlannerEvent> events,
    List<_Row> services,
  ) async {
    if (busy || view?['can_manage'] != true) return;
    final account = accountGeneration;
    final editable = events
        .where((e) => e.kind != _PlannerKind.occupied)
        .toList();
    if (editable.length == 1 && editable.single.kind == _PlannerKind.pause) {
      await editWindow(null, editable.single.data);
      return;
    }
    final choice = await privateDialog<VoidCallback>(
      builder: (ctx) {
        Widget action(
          IconData icon,
          String label,
          VoidCallback run, [
          String? detail,
        ]) => ListTile(
          leading: Icon(icon),
          title: Text(label),
          subtitle: detail == null ? null : Text(detail),
          onTap: () => Navigator.pop(ctx, run),
        );
        return SimpleDialog(
          title: Text(DateFormat("EEEE d MMMM 'kl.' HH:mm", 'sv').format(time)),
          children: [
            for (final event in events) ...[
              if (event.kind == _PlannerKind.pass)
                action(
                  Icons.edit_calendar_outlined,
                  'Ändra pass',
                  () => editWindow(null, event.data, services),
                  (event.data['titles'] as List).join(' · '),
                ),
              if (event.kind == _PlannerKind.pause)
                action(
                  Icons.free_breakfast_outlined,
                  'Ändra paus',
                  () => editWindow(null, event.data),
                ),
              if (event.kind == _PlannerKind.booking) ...[
                ListTile(
                  leading: const Icon(Icons.event_available),
                  title: Text(event.data['offer']['title']),
                  subtitle: Text('Bokat · ${when(event.data['offer'])}'),
                ),
                action(
                  Icons.contact_phone_outlined,
                  'Visa kundbokningen',
                  () => providerBooking(event.data),
                  event.data['buyer_display_name'] as String?,
                ),
              ],
            ],
            if (events.any((e) => e.kind == _PlannerKind.occupied) &&
                !events.any(
                  (e) =>
                      e.kind == _PlannerKind.pause ||
                      e.kind == _PlannerKind.booking,
                ))
              const ListTile(
                leading: Icon(Icons.block),
                title: Text('Tiden är upptagen'),
              ),
            if (services.isNotEmpty &&
                events.every((e) => e.kind != _PlannerKind.pass))
              action(
                Icons.more_time,
                'Lägg till ledig tid',
                () => editWindow(null, null, services, time),
              ),
            if (events.every(
              (e) =>
                  e.kind != _PlannerKind.pause &&
                  e.kind != _PlannerKind.booking &&
                  e.kind != _PlannerKind.occupied,
            ))
              action(
                Icons.free_breakfast_outlined,
                'Lägg in paus',
                () => editWindow(null, null, const [], time),
              ),
            TextButton(
              onPressed: () => Navigator.pop(ctx),
              child: const Text('Stäng'),
            ),
          ],
        );
      },
    );
    if (mounted && accountGeneration == account && view?['can_manage'] == true)
      choice?.call();
  }

  Widget publicationAction(_Row item, List<_Row> slots) {
    final hasTimes =
        (item['windows'] as List).isNotEmpty ||
        slots.any(
          (s) =>
              s['revision_id'] == item['revision_id'] && s['withdrawn'] != true,
        );
    final approved = item['sale_approved'] == true;
    if (approved &&
        item['published_at'] != null &&
        item['price_bound'] != false) {
      return const Text('Publicerat');
    }
    final colors = Theme.of(context).colorScheme;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (item['sales_grant_id'] != null && approved && hasTimes)
          const Text(
            'När du publicerar godkänner du erbjudandet för Exempelbolag AB. Priset inkluderar 25 % moms.',
          ),
        if (!approved)
          const Text(
            'Erbjudandet väntar på bolagets godkännande för försäljning.',
          )
        else if (!hasTimes)
          const Text('Välj lediga dagar och klockslag i nästa steg.'),
        const SizedBox(height: 8),
        FilledButton.icon(
          style: FilledButton.styleFrom(
            backgroundColor: colors.inverseSurface,
            foregroundColor: colors.onInverseSurface,
          ),
          onPressed: busy || !approved
              ? null
              : () => hasTimes ? publishOffer(item) : editWindow(item),
          icon: const Icon(Icons.publish_outlined),
          label: const Text('Publicera erbjudandet'),
        ),
      ],
    );
  }

  Widget offerCard(_Row item, List<_Row> slots) {
    final theme = Theme.of(context);
    final windows = (item['windows'] as List).cast<_Row>();
    final published =
        item['published_at'] != null && item['price_bound'] != false;
    final info = "${item['category_name'] ?? ''} · ${lengthPrices(item)}";
    return Card(
      key: ValueKey(item['revision_id']),
      color: theme.colorScheme.surface,
      margin: const EdgeInsets.only(top: 12),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (!published) Text('Utkast', style: theme.textTheme.labelMedium),
            Text(item['title'], style: theme.textTheme.titleLarge),
            Text(info),
            Text(
              "Minsta framförhållning: ${item['company_notice_minutes']} minuter",
            ),
            const SizedBox(height: 12),
            publicationAction(item, slots),
            const SizedBox(height: 8),
            if (!published)
              OutlinedButton.icon(
                onPressed: busy ? null : () => editWindow(item),
                icon: const Icon(Icons.more_time),
                label: const Text('Lägg till lediga tider'),
              ),
            Wrap(
              spacing: 8,
              children: [
                TextButton.icon(
                  onPressed: busy ? null : () => draft(item),
                  icon: const Icon(Icons.edit_outlined),
                  label: const Text('Ändra session'),
                ),
                TextButton.icon(
                  onPressed: busy ? null : () => removeOffer(item),
                  icon: const Icon(Icons.delete_outline),
                  label: const Text('Ta bort session'),
                ),
              ],
            ),
            if (!published && windows.isNotEmpty)
              ExpansionTile(
                tilePadding: EdgeInsets.zero,
                title: Text(
                  windows.length == 1
                      ? '1 sparat tidsintervall'
                      : '${windows.length} sparade tidsintervall',
                ),
                children: [
                  for (final w in windows)
                    ListTile(
                      contentPadding: EdgeInsets.zero,
                      title: Text(
                        DateFormat('EEEE d MMMM', 'sv').format(
                          sessionSwedishTime(DateTime.parse(w['starts_at'])),
                        ),
                      ),
                      subtitle: Text(
                        "${sessionClock(DateTime.parse(w['starts_at']))}–${sessionClock(DateTime.parse(w['ends_at']))}",
                      ),
                      leading: IconButton(
                        tooltip: 'Ändra starttider',
                        onPressed: busy ? null : () => editWindow(item, w),
                        icon: const Icon(Icons.edit_calendar_outlined),
                      ),
                      trailing: IconButton(
                        tooltip: 'Dra in intervallet',
                        icon: const Icon(Icons.remove_circle_outline),
                        onPressed: busy
                            ? null
                            : () => act(() async {
                                await ref
                                    .read(teacherSessionRepositoryProvider)
                                    .companyCommand(
                                      "availability/${w['id']}/withdraw",
                                      {},
                                    );
                              }),
                      ),
                    ),
                ],
              ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    ref.listen(teacherSessionRepositoryProvider, (previous, next) {
      if (identical(previous, next)) return;
      accountGeneration++;
      generation++;
      retry?.cancel();
      closePrivateDialog();
      setState(() {
        view = null;
        notice = null;
        attempts.clear();
        snapshot = null;
        consecutiveFailures = 0;
        busy = false;
      });
      load();
    });
    final data = view;
    if (data == null && notice == null && consecutiveFailures == 0)
      return const Center(child: CircularProgressIndicator());
    final own = (data?['own_slots'] as List? ?? []).cast<_Row>();
    final bookings = (data?['bookings'] as List? ?? []).cast<_Row>();
    final providerBookings = bookings.where((b) => b['providing'] == true).toList();
    final buyerBookings = bookings.where((b) => b['providing'] != true).toList();
    const labels = {
      'confirmed': 'Bokad',
      'fulfilled': 'Genomförd',
      'reserved': 'Reserverad – väntar på betalning',
      'review': 'Betalningen kontrolleras',
      'expired': 'Reservationen har upphört',
      'cancelled': 'Avbokad',
    };
    final repo = ref.read(teacherSessionRepositoryProvider);
    final query = GoRouter.maybeOf(context)?.state.uri.queryParameters;
    final returnedBooking = bookings
        .where(
          (b) =>
              b['order_id'] == widget.orderId &&
              b['preparation_available'] == true &&
              b['providing'] != true,
        )
        .firstOrNull;
    final services = (data?['own_offers'] as List? ?? [])
        .cast<_Row>()
        .where(
          (s) =>
              s['published_at'] != null &&
              s['test_artifact'] != true &&
              s['price_bound'] != false,
        )
        .toList();
    final passes = <String, _Row>{};
    for (final service in services) {
      for (final window in service['windows'] as List? ?? []) {
        final key =
            "${window['starts_at']}/${window['ends_at']}/${window['start_minutes']}";
        final pass = passes.putIfAbsent(
          key,
          () => {
            ...window,
            'id': null,
            'revision_ids': <String>[],
            'titles': <String>[],
            'window_ids': <String>[],
          },
        );
        pass['revision_ids'].add(service['revision_id']);
        pass['titles'].add(service['title']);
        pass['window_ids'].add(window['id']);
      }
    }
    final sortedPasses = passes.values.toList()
      ..sort(
        (a, b) => DateTime.parse(
          a['starts_at'],
        ).compareTo(DateTime.parse(b['starts_at'])),
      );
    final calendar = ListView(
      padding: const EdgeInsets.all(16),
      children: [
        if (returnedBooking != null)
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                children: [
                  Text(
                    'Din bokning är bekräftad',
                    style: Theme.of(context).textTheme.titleLarge,
                  ),
                  const SizedBox(height: 8),
                  FilledButton(
                    onPressed: busy ? null : () => preparation(returnedBooking),
                    child: const Text('Öppna Lisas fråga inför samtalet'),
                  ),
                ],
              ),
            ),
          ),
        if (notice != null) Semantics(liveRegion: true, child: Text(notice!)),
        if (data?['can_manage'] == true || providerBookings.isNotEmpty)
          CompanySessionProviderBookings(
            key: ValueKey(('provider-bookings', accountGeneration)),
            bookings: providerBookings,
            busy: busy,
            onOpen: providerBooking,
          ),
        if (data?['can_manage'] == true && data?['stockholm_today'] != null)
          Wrap(
            spacing: 8,
            runSpacing: 4,
            children: [
              if (services.isNotEmpty)
                FilledButton.icon(
                  onPressed: busy
                      ? null
                      : () => editWindow(null, null, services),
                  icon: const Icon(Icons.more_time),
                  label: const Text('Lägg till ledig tid'),
                ),
              OutlinedButton.icon(
                onPressed: busy ? null : () => editWindow(),
                icon: const Icon(Icons.free_breakfast_outlined),
                label: const Text('Lägg in paus'),
              ),
            ],
          ),
        if (data?['can_manage'] == true && data?['stockholm_today'] != null)
          _PerformerPlanner(
            key: ValueKey(accountGeneration),
            today: DateTime.parse("${data!['stockholm_today']}T00:00:00Z"),
            events: _plannerEvents(data, sortedPasses),
            busy: busy,
            onSelect: (time, events) =>
                selectPlannerTime(time, events, services),
          )
        else if (data != null && data['can_manage'] != true)
          CompanySessionPicker(
            view: data,
            busy: busy,
            onOrder: order,
            openWeb: openWebCalendar,
            initialRevision: query?['erbjudande'],
            initialTime: DateTime.tryParse(query?['start'] ?? '')?.toUtc(),
          ),
        if (consecutiveFailures > 0)
          Semantics(
            liveRegion: true,
            child: const Text(
              'Kalendern kunde inte uppdateras. Försöker igen.',
            ),
          ),
        if (data?['can_manage'] != true)
          Align(
            alignment: Alignment.centerLeft,
            child: TextButton(
              onPressed: busy ? null : load,
              child: const Text('Uppdatera kalendern'),
            ),
          ),
        if (data != null && data['can_manage'] == true) ...[
          if (sortedPasses.isNotEmpty)
            ExpansionTile(
              title: const Text('Planerade pass'),
              children: [
                for (final pass in sortedPasses)
                  ListTile(
                    title: Text(
                      "${DateFormat('EEE d MMM', 'sv').format(sessionSwedishTime(DateTime.parse(pass['starts_at'])))} · ${sessionClock(DateTime.parse(pass['starts_at']))}–${sessionClock(DateTime.parse(pass['ends_at']))}",
                    ),
                    subtitle: Text((pass['titles'] as List).join(' · ')),
                    leading: IconButton(
                      tooltip: 'Ändra pass',
                      icon: const Icon(Icons.edit_calendar_outlined),
                      onPressed: busy
                          ? null
                          : () => editWindow(null, pass, services),
                    ),
                    trailing: IconButton(
                      tooltip: 'Dra in passet',
                      icon: const Icon(Icons.remove_circle_outline),
                      onPressed: busy
                          ? null
                          : () async {
                              final yes = await privateDialog<bool>(
                                builder: (ctx) => AlertDialog(
                                  title: const Text('Dra in passet?'),
                                  content: const Text(
                                    'Lediga starter tas bort. Redan bokade samtal behåller sin tid.',
                                  ),
                                  actions: [
                                    TextButton(
                                      onPressed: () =>
                                          Navigator.pop(ctx, false),
                                      child: const Text('Behåll passet'),
                                    ),
                                    FilledButton(
                                      onPressed: () => Navigator.pop(ctx, true),
                                      child: const Text('Dra in passet'),
                                    ),
                                  ],
                                ),
                              );
                              if (yes == true &&
                                  mounted &&
                                  identical(
                                    repo,
                                    ref.read(teacherSessionRepositoryProvider),
                                  ))
                                await act(() async {
                                  await repo.companyCommand('passes/withdraw', {
                                    'window_ids': pass['window_ids'],
                                  });
                                });
                            },
                    ),
                  ),
              ],
            ),
          Card(
            color: Theme.of(context).colorScheme.surface,
            margin: EdgeInsets.zero,
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Row(
                    children: [
                      Expanded(
                        child: Text(
                          'Mina sessioner',
                          style: Theme.of(context).textTheme.headlineSmall,
                        ),
                      ),
                      IconButton(
                        onPressed: busy ? null : load,
                        tooltip: 'Uppdatera kalendern',
                        icon: const Icon(Icons.refresh),
                      ),
                    ],
                  ),
                  if ((data['own_offers'] as List? ?? []).isEmpty &&
                      own.isEmpty)
                    const Padding(
                      padding: EdgeInsets.only(bottom: 12),
                      child: Text(
                        'Skapa en session, välj dina lediga tider och publicera den i kalendern.',
                      ),
                    ),
                  FilledButton.tonalIcon(
                    style: FilledButton.styleFrom(
                      backgroundColor: Theme.of(
                        context,
                      ).colorScheme.secondaryContainer,
                      foregroundColor: Theme.of(
                        context,
                      ).colorScheme.onSecondaryContainer,
                    ),
                    onPressed: busy ? null : draft,
                    icon: const Icon(Icons.add),
                    label: const Text('Skapa och publicera en session'),
                  ),
                ],
              ),
            ),
          ),
          for (final item in (data['own_offers'] as List? ?? []).cast<_Row>())
            if (item['test_artifact'] == true)
              ListTile(
                title: Text(item['title']),
                subtitle: const Text(
                  'Testutkast · Skapa ett nytt erbjudande för försäljning.',
                ),
              )
            else
              offerCard(item, own),
          const SizedBox(height: 12),
          for (final pause in (data['own_breaks'] as List? ?? []).cast<_Row>())
            Material(
              type: MaterialType.transparency,
              child: ListTile(
                tileColor: Theme.of(context).colorScheme.errorContainer,
                textColor: Theme.of(context).colorScheme.onErrorContainer,
                leading: const Icon(Icons.block),
                title: Text(
                  "Otillgänglig · ${DateFormat('EEE d MMMM', 'sv').format(DateTime.parse(pause['day']))}",
                ),
                subtitle: Text(
                  "${pause['from_time']}–${pause['until_time']} (svensk tid)",
                ),
                trailing: TextButton(
                  onPressed: busy
                      ? null
                      : () => act(() async {
                          await repo.companyCommand(
                            "breaks/${pause['id']}/withdraw",
                            {},
                          );
                        }),
                  child: const Text('Ta bort paus'),
                ),
              ),
            ),
          for (final slot in own) ...[
            offer(slot),
            if (slot['withdrawn'] == true)
              const Text('Indragen tid')
            else if (slot['published'] != true &&
                !(data['own_offers'] as List? ?? []).any(
                  (o) => o['revision_id'] == slot['revision_id'],
                ))
              TextButton(
                onPressed: busy
                    ? null
                    : () => act(() async {
                        await repo.companyCommand(
                          'offers/${slot['revision_id']}/publish',
                          {},
                        );
                      }),
                child: const Text('Publicera erbjudandet'),
              )
            else if (slot['published'] == true)
              TextButton(
                onPressed: busy
                    ? null
                    : () => act(() async {
                        await repo.companyCommand(
                          'slots/${slot['slot_id']}/withdraw',
                          {},
                        );
                      }),
                child: const Text('Dra in tiden'),
              ),
          ],
        ],
        if (data != null) ...[
          if (buyerBookings.isNotEmpty)
            Text(
              'Mina bokningar',
              style: Theme.of(context).textTheme.titleLarge,
            ),
          for (final b in buyerBookings) ...[
            offer(b['offer']),
            Text(labels[b['state']] ?? 'Kontakta Aveli för besked.'),
            if (b['preparation_available'] == true && b != returnedBooking)
              TextButton(
                onPressed: busy ? null : () => preparation(b),
                child: const Text('Svara på Lisas fråga'),
              ),
            if (b['contact_available'] == true)
              TextButton(
                onPressed: busy ? null : () => contact(b),
                child: const Text('Visa eller ändra telefonnummer'),
              ),
            for (final doc in (b['documents'] as List? ?? []).cast<String>())
              ExpansionTile(
                title: Text(
                  doc.split('\n').first,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                ),
                children: [
                  SelectableText(doc),
                  TextButton(
                    onPressed: () async {
                      await Clipboard.setData(ClipboardData(text: doc));
                      if (mounted)
                        setState(() => notice = 'Underlaget har kopierats.');
                    },
                    child: const Text('Kopiera underlaget'),
                  ),
                ],
              ),
            if (b['confirmed'] == true) ...[
              if (b['cancelled'] != true && b['performed'] != true)
                TextButton(
                  onPressed: busy
                      ? null
                      : () => contractAction(b, 'cancel', 'Avboka sessionen'),
                  child: const Text('Avboka sessionen'),
                ),
              TextButton(
                onPressed: busy
                    ? null
                    : () => contractAction(b, 'withdraw', 'Ångra köpet'),
                child: const Text('Ångra köpet'),
              ),
              TextButton(
                onPressed: busy
                    ? null
                    : () => contractAction(
                        b,
                        'complaint_request',
                        'Reklamera sessionen',
                      ),
                child: const Text('Reklamera sessionen'),
              ),
            ],
            if (b['state'] == 'reserved' && b['providing'] != true)
              TextButton(
                onPressed: busy
                    ? null
                    : () => contractAction(b, 'release', 'Släpp reservationen'),
                child: const Text('Släpp reservationen'),
              ),
            if (kIsWeb && data['checkout_open'] == true && b['resume'] != null)
              TextButton(
                onPressed: busy
                    ? null
                    : () => order(b['offer'], resume: b['resume']),
                child: const Text('Fortsätt till betalning'),
              ),
          ],
        ],
      ],
    );
    if (data?['can_manage'] != true) return calendar;
    return Align(
      alignment: Alignment.topCenter,
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 1180),
        child: calendar,
      ),
    );
  }
}

class _Draft extends StatefulWidget {
  const _Draft(this.categories, this.existing);
  final _Row? existing;
  final List<String> categories;
  @override
  State<_Draft> createState() => _DraftState();
}

class _DraftState extends State<_Draft> {
  final fields = List.generate(4, (_) => TextEditingController());
  final extraLengths = <(TextEditingController, TextEditingController)>[];
  final question = TextEditingController();
  final noticeHours = TextEditingController(text: '1');
  String? error;
  String category = '';
  @override
  void initState() {
    super.initState();
    final offer = widget.existing;
    if (offer == null) return;
    category = offer['category_name'] as String? ?? '';
    fields[0].text = offer['title'];
    fields[1].text = offer['description'];
    for (final option in (offer['variants'] as List? ?? []).skip(1)) {
      extraLengths.add((
        TextEditingController(text: option['duration_minutes'].toString()),
        TextEditingController(text: (option['price_ore'] ~/ 100).toString()),
      ));
    }
    fields[2].text = offer['duration_minutes'].toString();
    fields[3].text = (offer['price_ore'] ~/ 100).toString();
    final minutes = offer['company_notice_minutes'] as int;
    noticeHours.text = minutes % 60 == 0
        ? (minutes ~/ 60).toString()
        : (minutes / 60).toString().replaceAll('.', ',');
    question.text = offer['preparation_question'] as String? ?? '';
  }

  @override
  void dispose() {
    for (final (length, price) in extraLengths) {
      length.dispose();
      price.dispose();
    }
    question.dispose();
    noticeHours.dispose();
    for (final f in fields) {
      f.dispose();
    }
    super.dispose();
  }

  void save({required bool chooseTimes}) {
    final length = int.tryParse(fields[2].text),
        price = int.tryParse(fields[3].text);
    final hours = double.tryParse(noticeHours.text.trim().replaceAll(',', '.'));
    if (hours == null ||
        !hours.isFinite ||
        hours < 1 ||
        hours * 60 > 59999 ||
        (hours * 60 - (hours * 60).round()).abs() > 0.000001) {
      setState(
        () => error = 'Ange minst 1 och under 1 000 timmar, i hela minuter.',
      );
      return;
    }
    if (category.isEmpty ||
        length == null ||
        price == null ||
        fields.take(2).any((v) => v.text.trim().isEmpty) ||
        length < 15 ||
        length > 180 ||
        length % 5 != 0 ||
        price < 200 ||
        price > 20000) {
      setState(
        () => error =
            'Fyll i alla uppgifter. Välj 15–180 minuter i femminuterssteg och ett pris på 200–20 000 kr.',
      );
      return;
    }
    final options = [(length, price)];
    for (final (lengthField, priceField) in extraLengths) {
      final minutes = int.tryParse(lengthField.text.trim());
      final kronor = int.tryParse(priceField.text.trim());
      if (minutes == null ||
          minutes < 15 ||
          minutes > 180 ||
          minutes % 5 != 0 ||
          kronor == null ||
          kronor < 200 ||
          kronor > 20000) {
        setState(
          () => error =
              'Ange 15–180 minuter i femminuterssteg och 200–20 000 kr för varje längd.',
        );
        return;
      }
      if (options.any((o) => o.$1 == minutes)) {
        setState(() => error = 'Ange varje längd en gång.');
        return;
      }
      options.add((minutes, kronor));
    }
    options.sort((a, b) => a.$1.compareTo(b.$1));
    Navigator.pop(context, (
      chooseTimes: chooseTimes,
      body: <String, dynamic>{
        'request_id': const Uuid().v4(),
        'category_name': category,
        'title': fields[0].text.trim(),
        'description': fields[1].text.trim(),
        'duration_minutes': options.first.$1,
        'price_ore': options.first.$2 * 100,
        'additional_variants': [
          for (final (minutes, kronor) in options.skip(1))
            {'duration_minutes': minutes, 'price_ore': kronor * 100},
        ],
        'company_notice_minutes': (hours * 60).round(),
        if (question.text.trim().isNotEmpty)
          'preparation_question': question.text.trim(),
      },
    ));
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: Text(widget.existing == null ? 'Skapa en session' : 'Ändra session'),
    content: SingleChildScrollView(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          const Text('Demo ringer kunden vid den bokade tiden.'),
          if (widget.existing != null)
            const Text(
              'När du sparar blir sessionen ett utkast. Lediga intervall som rymmer den nya längden följer med. Publicera igen för att ta emot nya bokningar. Befintliga bokningar behåller sina uppgifter.',
            ),
          SessionCategoryField(
            initialName: widget.existing?['category_name'],
            names: widget.categories,
            onChanged: (value) => category = value.trim(),
          ),
          for (final (i, label) in [
            'Sessionens titel',
            'Vad får kunden under sessionen?',
            'Längd i minuter',
            'Totalpris i kronor',
          ].indexed)
            TextField(
              controller: fields[i],
              keyboardType: i >= 2 ? TextInputType.number : TextInputType.text,
              decoration: InputDecoration(labelText: label),
            ),
          for (final pair in extraLengths)
            Row(
              key: ObjectKey(pair.$1),
              children: [
                Expanded(
                  child: TextField(
                    controller: pair.$1,
                    keyboardType: TextInputType.number,
                    decoration: const InputDecoration(
                      labelText: 'Längd i minuter',
                    ),
                  ),
                ),
                Expanded(
                  child: TextField(
                    controller: pair.$2,
                    keyboardType: TextInputType.number,
                    decoration: const InputDecoration(
                      labelText: 'Totalpris i kronor',
                    ),
                  ),
                ),
                IconButton(
                  tooltip: 'Ta bort längden',
                  icon: const Icon(Icons.remove_circle_outline),
                  onPressed: () {
                    setState(() => extraLengths.remove(pair));
                    pair.$1.dispose();
                    pair.$2.dispose();
                  },
                ),
              ],
            ),
          Align(
            alignment: Alignment.centerLeft,
            child: TextButton.icon(
              onPressed: () => setState(
                () => extraLengths.add((
                  TextEditingController(),
                  TextEditingController(),
                )),
              ),
              icon: const Icon(Icons.add),
              label: const Text('Lägg till längd'),
            ),
          ),
          TextField(
            controller: noticeHours,
            keyboardType: const TextInputType.numberWithOptions(decimal: true),
            decoration: const InputDecoration(
              labelText: 'Minsta framförhållning i timmar',
              helperText: 'Till exempel 1,5, 2 eller 24 timmar.',
            ),
          ),
          TextField(
            controller: question,
            maxLength: 280,
            maxLines: 2,
            decoration: const InputDecoration(
              labelText: 'Din fråga inför sessionen (valfri)',
              helperText:
                  'Skriv din egen fråga till kunden. Kunden kan svara före betalning och ändra sitt svar senare. Undvik känsliga personuppgifter.',
              helperMaxLines: 5,
            ),
          ),
          if (error != null) Text(error!),
        ],
      ),
    ),
    actions: [
      TextButton(
        onPressed: () => Navigator.pop(context),
        child: const Text('Avbryt'),
      ),
      TextButton(
        onPressed: () => save(chooseTimes: false),
        child: Text(
          widget.existing == null ? 'Spara utkast' : 'Spara ändringar',
        ),
      ),
      if (widget.existing == null)
        FilledButton(
          onPressed: () => save(chooseTimes: true),
          child: const Text('Välj lediga tider'),
        ),
    ],
  );
}
