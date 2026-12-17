import 'package:flutter/material.dart';
import 'package:intl/intl.dart';

import 'booking_checkout_link.dart' show formatKr;
import 'company_session_entry.dart' show sessionClock, sessionSwedishTime;

String? bookingTelephone(String value) {
  var number = value.trim().replaceAll(RegExp(r'[\s()\-]'), '');
  if (number.startsWith('00')) {
    number = '+${number.substring(2)}';
  } else if (number.startsWith('0')) {
    number = '+46${number.substring(1)}';
  }
  if (number.startsWith('+460')) {
    number = '+46${number.substring(4)}';
  }
  if (number.startsWith('+46') &&
      !RegExp(r'^\+46[1-9][0-9]{5,11}$').hasMatch(number)) {
    return null;
  }
  return RegExp(r'^\+[1-9][0-9]{6,14}$').hasMatch(number) ? number : null;
}

class BookingTelephoneField extends StatelessWidget {
  const BookingTelephoneField({
    super.key,
    this.initialValue,
    this.focusNode,
    required this.onChanged,
    this.errorText,
  });

  final String? initialValue, errorText;
  final FocusNode? focusNode;
  final ValueChanged<String> onChanged;

  @override
  Widget build(BuildContext context) => TextFormField(
    initialValue: initialValue,
    focusNode: focusNode,
    keyboardType: TextInputType.phone,
    textInputAction: TextInputAction.done,
    autofillHints: const [AutofillHints.telephoneNumber],
    decoration: InputDecoration(
      labelText: 'Ditt telefonnummer',
      hintText: '070-174 06 08',
      helperText:
          'Skriv ditt svenska nummer som vanligt. För utländska nummer, ange landskod.',
      helperMaxLines: 3,
      errorText: errorText,
      errorMaxLines: 3,
      prefixIcon: const Icon(Icons.phone_outlined),
    ),
    onChanged: onChanged,
  );
}

typedef BookingDetails = ({
  String telephone,
  bool earlyStart,
  bool? bookingSms,
  String? preparationAnswer,
});

class CompanySessionCheckoutDialog extends StatefulWidget {
  const CompanySessionCheckoutDialog({
    super.key,
    required this.slot,
    required this.terms,
    this.smsAvailable = false,
  });
  final Map<String, dynamic> slot;
  final String terms;
  final bool smsAvailable;

  @override
  State<CompanySessionCheckoutDialog> createState() =>
      _CompanySessionCheckoutDialogState();
}

class _CompanySessionCheckoutDialogState
    extends State<CompanySessionCheckoutDialog> {
  final phoneFocus = FocusNode();
  final consentKey = GlobalKey();
  String phone = '';
  String preparationAnswer = '';

  String? get question {
    final value = widget.slot['preparation_question'] as String?;
    return value == null || value.trim().isEmpty ? null : value;
  }

  bool early = false;
  bool bookingSms = true;
  bool attempted = false;

  bool get canReceiveSms =>
      widget.smsAvailable &&
      RegExp(
        r'^\+467(?:[02369][0-9]|8[0-24-9])[0-9]{6}$',
      ).hasMatch(bookingTelephone(phone) ?? '');

  DateTime get start => DateTime.parse(widget.slot['starts_at']).toUtc();
  bool get needsEarlyStart =>
      start.isBefore(DateTime.now().toUtc().add(const Duration(days: 14)));

  @override
  void dispose() {
    phoneFocus.dispose();
    super.dispose();
  }

  void submit() {
    final number = bookingTelephone(phone);
    setState(() => attempted = true);
    if (number == null) {
      phoneFocus.requestFocus();
      return;
    }
    if (needsEarlyStart && !early) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        final ctx = consentKey.currentContext;
        if (ctx != null) Scrollable.ensureVisible(ctx);
      });
      return;
    }
    Navigator.pop(context, (
      telephone: number,
      earlyStart: early,
      bookingSms: canReceiveSms ? bookingSms : null,
      preparationAnswer: question == null || preparationAnswer.trim().isEmpty
          ? null
          : preparationAnswer.trim(),
    ));
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final text = theme.textTheme;
    final slot = widget.slot;
    final duration = slot['duration_minutes'] as int;
    final end = start.add(Duration(minutes: duration));
    final endInSweden = sessionSwedishTime(end);
    final endLabel = DateUtils.isSameDay(sessionSwedishTime(start), endInSweden)
        ? sessionClock(end)
        : "${sessionClock(end)} (${DateFormat('d MMMM', 'sv').format(endInSweden)})";
    final date = DateFormat(
      'EEEE d MMMM yyyy',
      'sv',
    ).format(sessionSwedishTime(start));
    final price = formatKr(slot['price_ore']);
    final category = slot['category_name'] as String?;
    final compact = MediaQuery.sizeOf(context).width < 550;
    final pad = compact ? 18.0 : 28.0;
    final due = needsEarlyStart;
    return Dialog(
      insetPadding: EdgeInsets.symmetric(
        horizontal: compact ? 10 : 24,
        vertical: compact ? 12 : 24,
      ),
      clipBehavior: Clip.antiAlias,
      backgroundColor: colors.surface,
      constraints: const BoxConstraints(maxWidth: 570, maxHeight: 820),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(24)),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Flexible(
            child: SingleChildScrollView(
              padding: EdgeInsets.fromLTRB(pad, pad, pad, 14),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Semantics(
                    header: true,
                    child: Text(
                      'Din bokning med Demo',
                      style: text.headlineSmall?.copyWith(
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                  ),
                  const SizedBox(height: 4),
                  const Text('Demo ringer dig när det är dags för ert samtal.'),
                  const SizedBox(height: 18),
                  Container(
                    padding: const EdgeInsets.all(16),
                    decoration: BoxDecoration(
                      color: Color.alphaBlend(
                        colors.secondary.withValues(alpha: .10),
                        colors.surface,
                      ),
                      borderRadius: BorderRadius.circular(16),
                    ),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        if (category != null &&
                            category.isNotEmpty &&
                            category != slot['title'])
                          Text(category, style: text.labelMedium),
                        Text(
                          slot['title'],
                          style: text.titleLarge?.copyWith(
                            fontWeight: FontWeight.w700,
                          ),
                        ),
                        const SizedBox(height: 10),
                        Row(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            const Icon(Icons.calendar_today_outlined, size: 19),
                            const SizedBox(width: 8),
                            Expanded(
                              child: Text(
                                '${date[0].toUpperCase()}${date.substring(1)}\nKl. ${sessionClock(start)}–$endLabel · svensk tid · $duration min',
                              ),
                            ),
                          ],
                        ),
                        const SizedBox(height: 12),
                        Text(
                          slot['description'],
                          style: text.bodyMedium?.copyWith(height: 1.45),
                        ),
                        const Divider(height: 24),
                        SizedBox(
                          width: double.infinity,
                          child: Wrap(
                            spacing: 10,
                            alignment: WrapAlignment.spaceBetween,
                            crossAxisAlignment: WrapCrossAlignment.center,
                            children: [
                              const Text('Totalt inkl. moms'),
                              Text(
                                price,
                                style: text.titleMedium?.copyWith(
                                  fontWeight: FontWeight.w700,
                                ),
                              ),
                            ],
                          ),
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(height: 22),
                  BookingTelephoneField(
                    focusNode: phoneFocus,
                    errorText: attempted && bookingTelephone(phone) == null
                        ? 'Ange ett telefonnummer där Demo kan nå dig.'
                        : null,
                    onChanged: (value) => setState(() => phone = value),
                  ),
                  if (canReceiveSms)
                    SwitchListTile(
                      contentPadding: EdgeInsets.zero,
                      value: bookingSms,
                      onChanged: (value) => setState(() => bookingSms = value),
                      title: const Text('Få sms om din bokning'),
                      subtitle: const Text(
                        'Vi skickar sms via GatewayAPI efter betalningen och en timme före samtalet. Är det en timme eller mindre kvar får du bara bekräftelsen.',
                      ),
                    ),
                  if (question != null) ...[
                    const SizedBox(height: 20),
                    Text(
                      'Lisas fråga inför sessionen',
                      style: text.titleMedium,
                    ),
                    const SizedBox(height: 8),
                    Text(question!),
                    const SizedBox(height: 8),
                    TextFormField(
                      key: const ValueKey('checkout-preparation-answer'),
                      maxLength: 1000,
                      minLines: 2,
                      maxLines: 5,
                      decoration: const InputDecoration(
                        labelText: 'Ditt svar (valfritt)',
                        helperText:
                            'Demo får svaret tillsammans med bokningen. Du kan ändra det efter betalningen. Undvik känsliga personuppgifter.',
                        helperMaxLines: 4,
                      ),
                      onChanged: (value) => preparationAnswer = value,
                    ),
                  ],
                  const SizedBox(height: 16),
                  Text(
                    'Du bokar hos Exempelbolag AB. Efter betalningen får du din bokningsbekräftelse via mejl.',
                    style: text.bodyMedium,
                  ),
                  const SizedBox(height: 6),
                  ExpansionTile(
                    tilePadding: EdgeInsets.zero,
                    childrenPadding: const EdgeInsets.only(bottom: 12),
                    expandedAlignment: Alignment.centerLeft,
                    shape: const Border(),
                    collapsedShape: const Border(),
                    leading: const Icon(Icons.article_outlined),
                    title: const Text('Läs köpvillkoren'),
                    subtitle: const Text('Ångerrätt, avbokning och kontakt'),
                    children: [_BookingTerms(widget.terms)],
                  ),
                  if (due) ...[
                    const Divider(),
                    Padding(
                      key: consentKey,
                      padding: const EdgeInsets.only(top: 6),
                      child: Text(
                        'Samtal under ångerfristen',
                        style: text.titleSmall?.copyWith(
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                    ),
                    const SizedBox(height: 4),
                    const Text(
                      'Din tid infaller inom 14 dagar. Du kan också gå tillbaka och välja en senare tid.',
                    ),
                    CheckboxListTile(
                      value: early,
                      controlAffinity: ListTileControlAffinity.leading,
                      contentPadding: EdgeInsets.zero,
                      onChanged: (v) => setState(() => early = v == true),
                      title: const Text(
                        'Jag vill att sessionen börjar under ångerfristen. Jag godkänner att ångerrätten upphör när hela sessionen har genomförts.',
                      ),
                    ),
                    if (attempted && !early)
                      Semantics(
                        liveRegion: true,
                        child: Text(
                          'Bekräfta tidig start eller välj en senare tid.',
                          style: text.bodySmall?.copyWith(color: colors.error),
                        ),
                      ),
                  ],
                ],
              ),
            ),
          ),
          const Divider(height: 1),
          Padding(
            padding: EdgeInsets.fromLTRB(pad, 10, pad, compact ? 12 : 18),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text(
                  'När du beställer godkänner du köpvillkoren.',
                  style: text.bodySmall,
                  textAlign: TextAlign.center,
                ),
                const SizedBox(height: 6),
                OverflowBar(
                  alignment: MainAxisAlignment.spaceBetween,
                  overflowAlignment: OverflowBarAlignment.end,
                  spacing: 8,
                  children: [
                    TextButton(
                      onPressed: () => Navigator.pop(context),
                      child: const Text('Tillbaka'),
                    ),
                    FilledButton(
                      style: FilledButton.styleFrom(
                        backgroundColor: Color.alphaBlend(
                          Colors.black.withValues(alpha: .38),
                          colors.primary,
                        ),
                        foregroundColor: Colors.white,
                      ),
                      onPressed: submit,
                      child: Text('Beställ och betala $price'),
                    ),
                  ],
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _BookingTerms extends StatelessWidget {
  const _BookingTerms(this.source);
  final String source;

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final blocks = source.trim().split(RegExp(r'\r?\n\s*\r?\n'));
    return SelectionArea(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          for (final block in blocks)
            Padding(
              padding: const EdgeInsets.only(bottom: 10),
              child: block.startsWith('# ') || block.startsWith('## ')
                  ? Semantics(
                      header: true,
                      child: Text(
                        block.substring(block.indexOf(' ') + 1),
                        style:
                            (block.startsWith('# ')
                                    ? text.titleMedium
                                    : text.titleSmall)
                                ?.copyWith(fontWeight: FontWeight.w700),
                      ),
                    )
                  : Text(
                      block.replaceAll(RegExp(r'^- ', multiLine: true), '• '),
                      style: text.bodyMedium?.copyWith(height: 1.5),
                    ),
            ),
        ],
      ),
    );
  }
}
