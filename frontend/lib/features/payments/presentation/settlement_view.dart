import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../data/teacher_session_providers.dart';
import '../data/teacher_session_repository.dart';


String kronor(int ore) {
  final negative = ore < 0;
  final abs = ore.abs();
  final whole = (abs ~/ 100).toString().replaceAllMapped(
    RegExp(r'\B(?=(\d{3})+(?!\d))'),
    (_) => ' ',
  );
  final cents = (abs % 100).toString().padLeft(2, '0');
  return '${negative ? '−' : ''}$whole,$cents kr';
}

String _fill(String? text, Map<String, String> values) {
  var out = text ?? '';
  values.forEach((k, v) => out = out.replaceAll('{$k}', v));
  return out;
}

String _date(DateTime t) {
  String two(int n) => n.toString().padLeft(2, '0');
  return '${t.year}-${two(t.month)}-${two(t.day)} ${two(t.hour)}:${two(t.minute)}';
}

List<String> feeInvoiceLines(FeeInvoice i, Map<String, String> t) {
  final credit = i.kind == 'credit_note';
  final rate = (i.rateBp / 100).toStringAsFixed(i.rateBp % 100 == 0 ? 0 : 2);
  return [
    '${t['invoice.kind.${i.kind}'] ?? ''} · ${_fill(t['invoice.number'], {'number': '${i.number}'})}',
    if (credit && i.creditsNumber != null)
      _fill(t['invoice.credits'], {'number': '${i.creditsNumber}'}),
    _fill(t['invoice.issued_on'], {'at': i.issuedOn}),
    '${t['invoice.issuer'] ?? ''}: ${i.issuer['name'] ?? ''}, ${i.issuer['address'] ?? ''}',
    _fill(t['invoice.org_no'], {'value': i.issuer['org_no'] ?? ''}),
    _fill(t['invoice.vat_number'], {'value': i.issuer['vat_number'] ?? ''}),
    if (i.recipient != null)
      '${t['invoice.recipient'] ?? ''}: ${[i.recipient!['name'], i.recipient!['org_no'], i.recipient!['address']].whereType<String>().join(', ')}',
    _fill(t['invoice.service'], {
      'at': _date(i.sessionStartsAt),
      'price': kronor(i.sessionPriceOre),
    }),
    _fill(t['invoice.net'], {'amount': kronor(i.netOre)}),
    _fill(t['invoice.vat'], {'rate': rate, 'amount': kronor(i.vatOre)}),
    _fill(t[credit ? 'invoice.total.credit_note' : 'invoice.total'], {
      'amount': kronor(i.feeOre),
    }),
  ].where((l) => l.trim().isNotEmpty).toList();
}

List<String> statementLines(
  Map<String, Map<String, int>> s,
  Map<String, String> t,
) {
  int v(String k, String f) => s[k]?[f] ?? 0;
  return [
    _fill(t['settlement.sales'], {
      'count': '${v('sales', 'count')}',
      'amount': kronor(v('sales', 'gross_ore')),
    }),
    _fill(t['settlement.seller_share'], {
      'amount': kronor(v('sales', 'seller_share_ore')),
    }),
    _fill(t['settlement.fees'], {
      'amount': kronor(v('fees', 'fee_ore')),
      'vat': kronor(v('fees', 'vat_ore')),
    }),
    _fill(t['settlement.refunds'], {
      'count': '${v('refunds', 'count')}',
      'amount': kronor(v('refunds', 'amount_ore')),
    }),
    _fill(t['settlement.transfers'], {
      'count': '${v('transfers', 'count')}',
      'amount': kronor(v('transfers', 'amount_ore')),
    }),
    _fill(t['settlement.reversals'], {
      'count': '${v('reversals', 'count')}',
      'amount': kronor(v('reversals', 'amount_ore')),
    }),
  ].where((l) => l.trim().isNotEmpty).toList();
}

class SettlementView extends ConsumerStatefulWidget {
  const SettlementView({super.key, required this.darkNotice, this.now});
  final String darkNotice;

  final DateTime Function()? now;

  @override
  ConsumerState<SettlementView> createState() => _SettlementViewState();
}

class _SettlementViewState extends ConsumerState<SettlementView> {
  late final List<String> _months;
  late String _month;
  Map<String, Map<String, int>>? _statement;
  List<SellerDebt> _debts = const [];
  List<FeeInvoice> _invoices = const [];
  Map<String, String> _t = const {};
  String? _notice;

  @override
  void initState() {
    super.initState();
    final now = (widget.now ?? DateTime.now)();
    _months = [
      for (var i = 0; i < 12; i++)
        () {
          final d = DateTime(now.year, now.month - i);
          return '${d.year}-${d.month.toString().padLeft(2, '0')}';
        }(),
    ];
    _month = _months.first;
    _load();
  }

  Future<void> _load() async {
    final repo = ref.read(teacherSessionRepositoryProvider);
    try {
      final (statement, debts, texts) = await repo.statement(_month);
      final invoices = await repo.feeInvoices();
      if (!mounted) return;
      setState(() {
        _statement = statement;
        _debts = debts;
        _invoices = invoices.items;
        _t = {...texts, ...invoices.texts};
        _notice = null;
      });
    } on TeacherSessionsDark {
      if (mounted) setState(() => _notice = widget.darkNotice);
    } on TeacherSessionRefusal catch (e) {
      if (mounted) setState(() => _notice = e.message);
    } catch (_) {
      if (mounted) setState(() => _notice = 'Avräkningen kunde inte hämtas.');
    }
  }

  @override
  Widget build(BuildContext context) {
    if (_notice != null) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Text(_notice!, textAlign: TextAlign.center),
        ),
      );
    }
    if (_statement == null) {
      return const Center(child: CircularProgressIndicator());
    }
    return ListView(
      key: const Key('settlement-view'),
      padding: const EdgeInsets.all(16),
      children: [
        DropdownButton<String>(
          key: const Key('settlement-month'),
          value: _month,
          items: [
            for (final m in _months) DropdownMenuItem(value: m, child: Text(m)),
          ],
          onChanged: (m) {
            if (m == null || m == _month) return;
            setState(() => _month = m);
            _load();
          },
        ),
        const SizedBox(height: 8),
        for (final d in _debts)
          Padding(
            padding: const EdgeInsets.only(bottom: 8),
            child: Text(
              key: Key('seller-debt-${d.reservationId}'),
              _fill(
                _t[d.overdue ? 'settlement.debt_overdue' : 'settlement.debt'],
                {'amount': kronor(d.amountOre), 'at': _date(d.dueAt)},
              ),
              style: TextStyle(
                color: d.overdue ? Theme.of(context).colorScheme.error : null,
              ),
            ),
          ),
        for (final line in statementLines(_statement!, _t))
          Padding(padding: const EdgeInsets.only(bottom: 4), child: Text(line)),
        const SizedBox(height: 16),
        Text(
          _t['settlement.invoices'] ?? '',
          style: Theme.of(context).textTheme.titleMedium,
        ),
        if (_invoices.isEmpty) Text(_t['settlement.empty'] ?? ''),
        for (final i in _invoices)
          ListTile(
            key: Key('fee-invoice-${i.number}'),
            title: Text('${_t['invoice.kind.${i.kind}'] ?? ''} ${i.number}'),
            subtitle: Text('${i.issuedOn} · ${kronor(i.feeOre)}'),
            onTap: () => showDialog<void>(
              context: context,
              builder: (context) => AlertDialog(
                content: SingleChildScrollView(
                  child: Column(
                    key: const Key('fee-invoice-detail'),
                    mainAxisSize: MainAxisSize.min,
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      for (final line in feeInvoiceLines(i, _t))
                        Padding(
                          padding: const EdgeInsets.only(bottom: 4),
                          child: SelectableText(line),
                        ),
                    ],
                  ),
                ),
                actions: [
                  TextButton(
                    onPressed: () => Navigator.of(context).pop(),
                    child: Text(_t['action.close'] ?? 'Stäng'),
                  ),
                ],
              ),
            ),
          ),
      ],
    );
  }
}
