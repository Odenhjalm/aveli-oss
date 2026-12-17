import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/features/gift_cards/data/gift_card_api.dart';
import 'package:aveli/features/gift_cards/presentation/gift_card_pages.dart';

class GiftRedeemSection extends ConsumerStatefulWidget {
  const GiftRedeemSection({super.key});

  @override
  ConsumerState<GiftRedeemSection> createState() => _GiftRedeemSectionState();
}

class _GiftRedeemSectionState extends ConsumerState<GiftRedeemSection> {
  final _code = TextEditingController();
  final _form = GlobalKey<FormState>();
  late final GiftIdentity _identity = ref.read(giftIdentityProvider);
  bool _busy = false;
  bool _refreshing = false;
  bool _refreshFailed = false;
  AppFailure? _failure;
  GiftRedemption? _receipt;
  EntryState? _entry;

  bool get _current => mounted && ref.read(giftIdentityProvider) == _identity;

  @override
  void dispose() {
    _code.dispose();
    super.dispose();
  }

  Future<void> _redeem() async {
    if (_busy || _form.currentState?.validate() != true) return;
    setState(() {
      _busy = true;
      _failure = null;
    });
    try {
      final receipt = await ref.read(giftCardApiProvider).redeem(_code.text);
      if (!_current) return;
      setState(() {
        _receipt = receipt;
        _code.clear();
      });
      invalidateGiftAccess(ref);
      unawaited(_refreshAccess());
    } catch (error, stackTrace) {
      if (_current) {
        setState(() => _failure = AppFailure.from(error, stackTrace));
      }
    } finally {
      if (_current) setState(() => _busy = false);
    }
  }

  Future<void> _refreshAccess() async {
    if (!_current || _refreshing) return;
    setState(() => _refreshing = true);
    try {
      final entry = await ref
          .read(authControllerProvider.notifier)
          .refreshEntryState();
      if (_current) {
        setState(() {
          _entry = entry;
          _refreshFailed = entry == null;
        });
      }
    } catch (_) {
      if (_current) setState(() => _refreshFailed = true);
    } finally {
      if (_current) setState(() => _refreshing = false);
    }
  }

  void _another() => setState(() {
    _receipt = null;
    _entry = null;
    _refreshFailed = false;
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final receipt = _receipt;
    if (receipt != null) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Icon(
                Icons.check_circle_rounded,
                color: theme.colorScheme.primary,
              ),
              const SizedBox(width: 8),
              Expanded(
                child: Text(
                  'Presentkortet är inlöst',
                  style: theme.textTheme.titleSmall,
                ),
              ),
            ],
          ),
          const SizedBox(height: 8),
          Semantics(
            liveRegion: true,
            child: Text(
              giftRedemptionMessage(receipt),
              key: const ValueKey('profile-gift-redemption-message'),
            ),
          ),
          if (_refreshFailed) ...[
            const SizedBox(height: 8),
            const Text('Vi kunde inte uppdatera kursvyn just nu.'),
            TextButton(
              onPressed: _refreshing ? null : _refreshAccess,
              child: const Text('Uppdatera min åtkomst'),
            ),
          ],
          const SizedBox(height: 12),
          Wrap(
            spacing: 12,
            runSpacing: 8,
            children: [
              FilledButton(
                onPressed: _refreshing || _entry == null
                    ? null
                    : () => context.go(
                        giftRedemptionDestination(receipt, _entry!),
                      ),
                child: Text(
                  _refreshing
                      ? 'Uppdaterar åtkomst…'
                      : receipt.isPackage
                      ? 'Öppna mina kurser'
                      : 'Öppna kursen',
                ),
              ),
              TextButton(
                onPressed: _another,
                child: const Text('Lös in ett till'),
              ),
            ],
          ),
        ],
      );
    }
    return Form(
      key: _form,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          TextFormField(
            key: const ValueKey('profile-gift-code'),
            controller: _code,
            enabled: !_busy,
            autocorrect: false,
            enableSuggestions: false,
            maxLength: 100,
            textInputAction: TextInputAction.done,
            decoration: const InputDecoration(
              labelText: 'Presentkortskod',
              hintText: 'Klistra in koden du har fått',
              counterText: '',
            ),
            validator: (value) => value == null || value.trim().isEmpty
                ? 'Ange koden från ditt presentkort.'
                : null,
            onFieldSubmitted: (_) => _redeem(),
          ),
          if (_failure != null) ...[
            const SizedBox(height: 8),
            Semantics(
              liveRegion: true,
              child: Text(
                _failure!.message,
                style: TextStyle(color: theme.colorScheme.error),
              ),
            ),
          ],
          const SizedBox(height: 12),
          Align(
            alignment: Alignment.centerLeft,
            child: FilledButton.icon(
              key: const ValueKey('profile-gift-redeem'),
              onPressed: _busy ? null : _redeem,
              icon: Icon(
                _busy
                    ? Icons.hourglass_top_rounded
                    : Icons.card_giftcard_rounded,
              ),
              label: Text(_busy ? 'Löser in…' : 'Lös in presentkort'),
            ),
          ),
        ],
      ),
    );
  }
}
