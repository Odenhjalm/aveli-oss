import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/gift_cards/data/gift_card_api.dart';

class GiftDeliveryPanel extends ConsumerStatefulWidget {
  const GiftDeliveryPanel({
    super.key,
    required this.card,
    required this.orderId,
    required this.title,
    this.redemptionUrl,
  });

  final GiftDeliveryCard card;
  final String orderId;
  final String title;
  final Uri? redemptionUrl;

  @override
  ConsumerState<GiftDeliveryPanel> createState() => _GiftDeliveryPanelState();
}

class _GiftDeliveryPanelState extends ConsumerState<GiftDeliveryPanel> {
  final _address = TextEditingController();
  final _form = GlobalKey<FormState>();
  bool _manual = false;
  bool _sending = false;
  String? _response;
  String? _error;

  @override
  void dispose() {
    _address.dispose();
    super.dispose();
  }

  Future<void> _send() async {
    if (_sending || _form.currentState?.validate() != true) return;
    setState(() {
      _sending = true;
      _error = null;
    });
    try {
      final state = await ref
          .read(giftCardApiProvider)
          .sendCard(widget.orderId, widget.card.number, _address.text);
      if (mounted) setState(() => _response = state);
    } catch (error, stack) {
      if (mounted) {
        setState(() => _error = AppFailure.from(error, stack).message);
      }
    } finally {
      if (mounted) setState(() => _sending = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final card = widget.card;
    if (card.status != GiftOrderStatus.issued) {
      if (card.status != GiftOrderStatus.redeemed) {
        return const SizedBox.shrink();
      }
      return ListTile(
        title: Text('Presentkort ${card.number}'),
        trailing: const Text('Inlöst'),
      );
    }
    final mailState = widget.card.emailState ?? _response;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Form(
          key: _form,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(
                'Presentkort ${card.number}',
                style: Theme.of(context).textTheme.titleMedium,
              ),
              if (mailState != null)
                Text(switch (mailState) {
                  'sent' => 'Presentkortet har skickats till din vän.',
                  'queued' =>
                    'Presentkortet väntar på att skickas till din vän.',
                  _ =>
                    'Mejlet kunde inte skickas. Du kan ge bort koden för hand.',
                }),
              CheckboxListTile(
                contentPadding: EdgeInsets.zero,
                controlAffinity: ListTileControlAffinity.leading,
                value: _manual,
                onChanged: _sending
                    ? null
                    : (v) => setState(() {
                        _manual = v ?? false;
                        _error = null;
                      }),
                title: Text(
                  mailState == null
                      ? 'Jag saknar mottagarens e-postadress'
                      : 'Visa koden',
                ),
              ),
              if (_manual) ...[
                SelectableText(
                  card.code!,
                  style: Theme.of(context).textTheme.titleMedium,
                ),
                Text(
                  'Skriv gärna koden i ett kort. Din vän kan lösa in den en gång på sitt Aveli-konto.',
                ),
                TextButton.icon(
                  icon: const Icon(Icons.copy),
                  label: const Text('Kopiera presentkortskoden'),
                  onPressed: () async {
                    await Clipboard.setData(ClipboardData(text: card.code!));
                    if (context.mounted) {
                      ScaffoldMessenger.of(context).showSnackBar(
                        const SnackBar(content: Text('Koden har kopierats.')),
                      );
                    }
                  },
                ),
                if (widget.redemptionUrl != null)
                  TextButton(
                    onPressed: () async {
                      await Clipboard.setData(
                        ClipboardData(
                          text:
                              'Du har fått ${widget.title} i present hos Aveli!\nKod: ${card.code}\nLös in på ditt eget konto: ${widget.redemptionUrl}',
                        ),
                      );
                      if (context.mounted) {
                        ScaffoldMessenger.of(context).showSnackBar(
                          const SnackBar(
                            content: Text(
                              'Gåvan med kod och länk har kopierats.',
                            ),
                          ),
                        );
                      }
                    },
                    child: const Text('Kopiera gåva med inlösningslänk'),
                  ),
              ] else if (mailState == null) ...[
                TextFormField(
                  controller: _address,
                  enabled: !_sending,
                  keyboardType: TextInputType.emailAddress,
                  autocorrect: false,
                  decoration: const InputDecoration(
                    labelText: 'Mottagarens e-postadress',
                  ),
                  validator: (v) =>
                      RegExp(
                        r'^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$',
                      ).hasMatch(v?.trim() ?? '')
                      ? null
                      : 'Ange en giltig e-postadress.',
                ),
                const SizedBox(height: 8),
                FilledButton(
                  onPressed: _sending ? null : _send,
                  child: Text(_sending ? 'Skickar…' : 'Mejla presentkortet'),
                ),
              ],
              if (_error != null)
                Semantics(liveRegion: true, child: Text(_error!)),
            ],
          ),
        ),
      ),
    );
  }
}
