import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:uuid/uuid.dart';

import '../data/teacher_session_providers.dart';
import '../data/teacher_session_repository.dart';


String _fmt(DateTime t) {
  String two(int n) => n.toString().padLeft(2, '0');
  return '${t.year}-${two(t.month)}-${two(t.day)} ${two(t.hour)}:${two(t.minute)}';
}

String _fill(Map<String, String> t, String key, {DateTime? at, String? note}) {
  var out = t[key] ?? '';
  if (at != null) out = out.replaceAll('{at}', _fmt(at));
  if (note != null) out = out.replaceAll('{note}', note);
  return out;
}

List<String> bookingMoneyLines(BookingMoney m, Map<String, String> t) => [
  if ((t['state.${m.viewer}.${m.state}'] ?? t['state.${m.state}']) != null)
    (t['state.${m.viewer}.${m.state}'] ?? t['state.${m.state}'])!,
  if (m.actions.contains('cancel') && m.freeCancelUntil != null)
    _fill(t, 'label.free_cancel_until', at: m.freeCancelUntil),
  if (m.actions.contains('withdraw_contract') && m.withdrawalUntil != null)
    _fill(t, 'label.withdrawal_until', at: m.withdrawalUntil),
  if (m.earlyStartRequestedAt != null && m.viewer == 'buyer')
    t['label.early_start_requested'] ?? '',
  if (m.withdrawalReceiptAt != null)
    _fill(t, 'withdrawal.receipt', at: m.withdrawalReceiptAt),
  if (m.release != null) t['label.release.${m.release}'] ?? '',
  if (m.state == 'holding' && m.releaseTimerAt != null)
    _fill(t, 'label.release_timer', at: m.releaseTimerAt),
  if (m.caseReason != null && t['objection.reason.${m.caseReason}'] != null)
    '${t[m.viewer == 'buyer' ? 'objection.reason.selector' : 'label.case_reason'] ?? ''} ${t['objection.reason.${m.caseReason}']}',
  if (m.caseOpen && m.caseRefundDueAt != null)
    _fill(t, 'label.case_open', at: m.caseRefundDueAt),
  if (m.caseEscalated && m.caseOpen) t['label.case_escalated'] ?? '',
  if (m.caseOutcome != null) t['label.case.outcome.${m.caseOutcome}'] ?? '',
  if (m.caseNote != null) _fill(t, 'label.case_note', note: m.caseNote),
  if (m.compensationState != null)
    t['compensation.${m.compensationState}'] ?? '',
  if (m.compensationState == 'seller_debt' && m.debtDueAt != null)
    _fill(t, 'label.debt_due', at: m.debtDueAt),
  if (m.payoutStatus != null) t['payout.status.${m.payoutStatus}'] ?? '',
  if (m.payoutStatus != null && m.payoutReadAt != null)
    _fill(t, 'label.payout_read_at', at: m.payoutReadAt),
  if (m.refundProviderState == 'booked' && m.refundBookedOn != null)
    (t['label.refund_booked'] ?? '').replaceAll('{at}', m.refundBookedOn!)
  else if (m.refundBasis != null)
    t[m.viewer == 'buyer' ? 'refund.requested' : 'refund.requested.other'] ??
        '',
  if (m.viewer != 'reviewer')
    (t['label.booking_ref'] ?? '').replaceAll('{ref}', m.reservationId),
].where((l) => l.trim().isNotEmpty).toList();

Future<bool> _confirm(
  BuildContext context,
  Map<String, String> t,
  String key,
) async {
  final text = t[key];
  if (text == null) return true;
  final ok = await showDialog<bool>(
    context: context,
    builder: (context) => AlertDialog(
      content: Text(text),
      actions: [
        TextButton(
          key: const Key('money-confirm-no'),
          onPressed: () => Navigator.of(context).pop(false),
          child: Text(t['confirm.no'] ?? 'Avbryt'),
        ),
        FilledButton(
          key: const Key('money-confirm-yes'),
          onPressed: () => Navigator.of(context).pop(true),
          child: Text(t['confirm.yes'] ?? 'Ja'),
        ),
      ],
    ),
  );
  return ok == true;
}

Future<(String, String?)?> _objection(
  BuildContext context,
  Map<String, String> t,
) {
  String? reason;
  final note = TextEditingController();
  return showDialog<(String, String?)>(
    context: context,
    builder: (context) => StatefulBuilder(
      builder: (context, setLocal) => AlertDialog(
        content: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(t['confirm.object'] ?? ''),
              const SizedBox(height: 12),
              Text(t['objection.reason.selector'] ?? ''),
              RadioGroup<String>(
                groupValue: reason,
                onChanged: (v) => setLocal(() => reason = v),
                child: Column(
                  children: [
                    for (final r in const ['not_held', 'cut_short', 'other'])
                      RadioListTile<String>(
                        key: Key('objection-reason-$r'),
                        value: r,
                        title: Text(t['objection.reason.$r'] ?? r),
                      ),
                  ],
                ),
              ),
              TextField(
                key: const Key('objection-note'),
                controller: note,
                maxLength: 500,
                maxLines: 3,
                decoration: InputDecoration(
                  labelText: t['objection.note.label'],
                ),
              ),
            ],
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(),
            child: Text(t['confirm.no'] ?? 'Avbryt'),
          ),
          FilledButton(
            key: const Key('objection-submit'),
            onPressed: reason == null
                ? null
                : () => Navigator.of(context).pop((reason!, note.text)),
            child: Text(t['action.object'] ?? ''),
          ),
        ],
      ),
    ),
  );
}

Future<String?> showBookingMoney(
  BuildContext context,
  WidgetRef ref,
  String reservationId, {
  required String darkNotice,
}) async {
  final repo = ref.read(teacherSessionRepositoryProvider);
  BookingMoney money;
  Map<String, String> t;
  try {
    (money, t) = await repo.bookingMoney(reservationId);
  } on TeacherSessionsDark {
    return darkNotice;
  } on TeacherSessionRefusal catch (e) {
    return e.message;
  }
  if (!context.mounted) return null;
  final action = await showModalBottomSheet<String>(
    context: context,
    isScrollControlled: true,
    builder: (context) => SafeArea(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          key: const Key('booking-money-sheet'),
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            for (final line in bookingMoneyLines(money, t))
              Padding(
                padding: const EdgeInsets.only(bottom: 6),
                child: Text(line),
              ),
            const SizedBox(height: 8),
            for (final a in money.actions)
              Padding(
                padding: const EdgeInsets.only(top: 6),
                child: OutlinedButton(
                  key: Key('money-$a'),
                  onPressed: () => Navigator.of(context).pop(a),
                  child: Text(t['action.$a'] ?? a),
                ),
              ),
          ],
        ),
      ),
    ),
  );
  if (action == null || !context.mounted) return null;
  String? reason, note;
  if (action == 'object') {
    final form = await _objection(context, t);
    if (form == null) return null;
    (reason, note) = form;
  } else if (!await _confirm(context, t, 'confirm.$action')) {
    return null;
  }
  try {
    await repo.bookingCommand(
      reservationId,
      action,
      commandId: const Uuid().v4(),
      reason: reason,
      note: note,
    );
  } on TeacherSessionsDark {
    return darkNotice;
  } on TeacherSessionRefusal catch (e) {
    return e.message;
  }
  return null;
}

class MoneyCaseList extends ConsumerWidget {
  const MoneyCaseList({
    super.key,
    required this.cases,
    required this.texts,
    required this.onDecided,
    this.onRerun,
  });
  final List<BookingMoney> cases;
  final Map<String, String> texts;
  final Future<void> Function(String reservationId, String outcome) onDecided;
  final Future<void> Function(
    String reservationId,
    String operation,
    String actionRef,
  )?
  onRerun;

  Future<String?> _actionRef(BuildContext context) {
    final field = TextEditingController();
    return showDialog<String>(
      context: context,
      builder: (context) => AlertDialog(
        content: TextField(
          key: const Key('rerun-action-ref'),
          controller: field,
          maxLength: 200,
          decoration: InputDecoration(
            labelText: texts['rerun.action_ref.label'],
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(),
            child: Text(texts['confirm.no'] ?? 'Avbryt'),
          ),
          FilledButton(
            key: const Key('rerun-submit'),
            onPressed: () => Navigator.of(context).pop(field.text),
            child: Text(texts['action.rerun'] ?? ''),
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    if (cases.isEmpty) {
      return Center(child: Text(texts['empty.cases'] ?? ''));
    }
    return ListView(
      children: [
        for (final c in cases)
          Card(
            key: Key('case-${c.reservationId}'),
            margin: const EdgeInsets.all(8),
            child: Padding(
              padding: const EdgeInsets.all(12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  if (c.startsAt != null) Text(_fmt(c.startsAt!)),
                  if (c.kind == 'blocked_release')
                    Text(texts['label.blocked_case'] ?? ''),
                  if (c.kind == 'exhausted')
                    Text(texts['label.exhausted.${c.operation}'] ?? ''),
                  if (c.kind == 'seller_debt')
                    Text(texts['label.seller_debt'] ?? ''),
                  if (c.kind == 'dispute_reconciliation')
                    Text(texts['label.dispute_reconciliation'] ?? ''),
                  if (c.kind != 'exhausted')
                    for (final line in bookingMoneyLines(c, texts)) Text(line),
                  const SizedBox(height: 8),
                  Wrap(
                    spacing: 8,
                    children: [
                      if (c.kind == 'exhausted' && onRerun != null)
                        OutlinedButton(
                          key: Key('rerun-${c.reservationId}'),
                          onPressed: () async {
                            final note = await _actionRef(context);
                            if (note != null && note.trim().isNotEmpty) {
                              await onRerun!(
                                c.reservationId,
                                c.operation!,
                                note,
                              );
                            }
                          },
                          child: Text(texts['action.rerun'] ?? ''),
                        ),
                      for (final outcome in c.actions.where(
                        (a) => const [
                          'uphold',
                          'reject',
                          'refund_buyer',
                          'write_off_debt',
                        ].contains(a),
                      ))
                        OutlinedButton(
                          key: Key('case-$outcome-${c.reservationId}'),
                          onPressed: () async {
                            if (await _confirm(
                              context,
                              texts,
                              'confirm.case.$outcome',
                            )) {
                              await onDecided(c.reservationId, outcome);
                            }
                          },
                          child: Text(texts['action.$outcome'] ?? outcome),
                        ),
                    ],
                  ),
                ],
              ),
            ),
          ),
      ],
    );
  }
}

String _kr(int ore) {
  final s = '${ore ~/ 100}'.replaceAllMapped(
    RegExp(r'\B(?=(\d{3})+(?!\d))'),
    (_) => ' ',
  );
  return '$s kr';
}

class ErrorRecoveryPanel extends ConsumerStatefulWidget {
  const ErrorRecoveryPanel({
    super.key,
    required this.texts,
    required this.onRecorded,
  });
  final Map<String, String> texts;
  final Future<void> Function() onRecorded;

  @override
  ConsumerState<ErrorRecoveryPanel> createState() => _ErrorRecoveryPanelState();
}

class _ErrorRecoveryPanelState extends ConsumerState<ErrorRecoveryPanel> {
  static const reasons = [
    'duplicate_payment',
    'wrong_amount',
    'wrong_booking',
    'operator_error',
  ];
  final _ref = TextEditingController();
  BookingMoney? _booking;
  Map<String, String> _t = const {};
  String? _message;
  bool _busy = false;

  Map<String, String> get t => {...widget.texts, ..._t};

  @override
  void dispose() {
    _ref.dispose();
    super.dispose();
  }

  Future<void> _lookup() async {
    final ref = _ref.text.trim();
    if (ref.isEmpty) return;
    setState(() {
      _busy = true;
      _message = null;
      _booking = null;
    });
    try {
      final (booking, texts) = await ref_.reviewBooking(ref);
      if (!mounted) return;
      setState(() {
        _booking = booking;
        _t = texts;
      });
    } on TeacherSessionRefusal catch (e) {
      if (mounted) setState(() => _message = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  TeacherSessionRepository get ref_ =>
      ref.read(teacherSessionRepositoryProvider);

  Future<String?> _reason() {
    String? reason;
    return showDialog<String>(
      context: context,
      builder: (context) => StatefulBuilder(
        builder: (context, setLocal) => AlertDialog(
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(t['error_reason.selector'] ?? ''),
                RadioGroup<String>(
                  groupValue: reason,
                  onChanged: (v) => setLocal(() => reason = v),
                  child: Column(
                    children: [
                      for (final r in reasons)
                        RadioListTile<String>(
                          key: Key('error-reason-$r'),
                          value: r,
                          title: Text(t['error_reason.$r'] ?? r),
                        ),
                    ],
                  ),
                ),
                const SizedBox(height: 8),
                Text(t['confirm.recover_error'] ?? ''),
              ],
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.of(context).pop(),
              child: Text(t['confirm.no'] ?? 'Avbryt'),
            ),
            FilledButton(
              key: const Key('error-recovery-submit'),
              onPressed: reason == null
                  ? null
                  : () => Navigator.of(context).pop(reason),
              child: Text(t['action.recover_error'] ?? ''),
            ),
          ],
        ),
      ),
    );
  }

  Future<void> _recover(BookingMoney b) async {
    final reason = await _reason();
    if (reason == null || !mounted) return;
    setState(() {
      _busy = true;
      _message = null;
    });
    try {
      final after = await ref_.recoverError(
        b.reservationId,
        reason,
        commandId: const Uuid().v4(),
      );
      if (!mounted) return;
      setState(() {
        _booking = after;
        _message = t['recovery.recorded'];
      });
      await widget.onRecorded();
    } on TeacherSessionRefusal catch (e) {
      if (mounted) setState(() => _message = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final b = _booking;
    return Card(
      key: const Key('error-recovery-panel'),
      margin: const EdgeInsets.all(8),
      child: ExpansionTile(
        title: Text(t['recovery.title'] ?? ''),
        childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 16),
        expandedCrossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(t['recovery.intro'] ?? ''),
          const SizedBox(height: 8),
          Row(
            children: [
              Expanded(
                child: TextField(
                  key: const Key('error-recovery-ref'),
                  controller: _ref,
                  decoration: InputDecoration(
                    labelText: t['recovery.ref.label'],
                  ),
                  onSubmitted: (_) => _lookup(),
                ),
              ),
              const SizedBox(width: 8),
              OutlinedButton(
                key: const Key('error-recovery-lookup'),
                onPressed: _busy ? null : _lookup,
                child: Text(t['action.lookup'] ?? ''),
              ),
            ],
          ),
          if (b != null) ...[
            const SizedBox(height: 12),
            if (b.startsAt != null) Text(_fmt(b.startsAt!)),
            if (b.priceOre != null) Text(_kr(b.priceOre!)),
            for (final line in bookingMoneyLines(b, t)) Text(line),
            const SizedBox(height: 8),
            if (b.actions.contains('recover_error'))
              FilledButton(
                key: const Key('error-recovery-start'),
                onPressed: _busy ? null : () => _recover(b),
                child: Text(t['action.recover_error'] ?? ''),
              )
            else if (_message == null)
              Text(t['recovery.not_offered'] ?? ''),
          ],
          if (_message != null)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Text(_message!, key: const Key('error-recovery-message')),
            ),
        ],
      ),
    );
  }
}
