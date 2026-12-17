import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/release/learner_release_ui_policy.dart';
import 'package:aveli/features/gift_cards/data/gift_card_api.dart';
import 'package:aveli/features/gift_cards/presentation/gift_purchase_button.dart';

const _noticeKey = 'aveli_god_jul_2026_shown';
const _noticeStorage = FlutterSecureStorage();
final _seenOnDevice = FutureProvider<bool>((ref) async {
  try {
    return await _noticeStorage.read(key: _noticeKey) == '1';
  } catch (_) {
    return false;
  }
});

Future<void> _rememberNotice() async {
  try {
    await _noticeStorage.write(key: _noticeKey, value: '1');
  } catch (_) {
  }
}

enum _NoticeState { unseen, visible, dismissed }

final _noticeState = StateProvider<_NoticeState>((ref) => _NoticeState.unseen);
final adventNoticeAvailableProvider = FutureProvider.autoDispose<bool>(
  (ref) => ref.watch(giftCardApiProvider).adventCampaign(),
);

class AdventGiftNotice extends ConsumerWidget {
  const AdventGiftNotice({super.key, required this.onBrowse});
  final VoidCallback onBrowse;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final state = ref.watch(_noticeState);
    if (state == _NoticeState.dismissed ||
        !isAdventGiftCampaign(ref.watch(giftClockProvider)())) {
      return const SizedBox.shrink();
    }
    if (state == _NoticeState.unseen) {
      if (ref.watch(_seenOnDevice).asData?.value != false ||
          ref.watch(adventNoticeAvailableProvider).asData?.value != true) {
        return const SizedBox.shrink();
      }
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (context.mounted && ref.read(_noticeState) == _NoticeState.unseen) {
          ref.read(_noticeState.notifier).state = _NoticeState.visible;
          unawaited(_rememberNotice());
        }
      });
    }
    final canBrowse =
        ref.watch(appConfigProvider).stripePurchaseInitiationEnabled &&
        !ref.watch(learnerReleaseUiPolicyProvider).hideCheckout;
    void dismiss() {
      ref.read(_noticeState.notifier).state = _NoticeState.dismissed;
    }

    return BlockSemantics(
      child: Stack(
        fit: StackFit.expand,
        children: [
          ModalBarrier(
            color: Colors.black54,
            dismissible: true,
            semanticsLabel: MaterialLocalizations.of(
              context,
            ).modalBarrierDismissLabel,
            onDismiss: dismiss,
          ),
          SafeArea(
            child: AlertDialog(
              scrollable: true,
              constraints: const BoxConstraints(maxWidth: 400),
              backgroundColor: const Color(0xFFFFFAEE),
              titleTextStyle: const TextStyle(
                fontFamily: 'PlayfairDisplay',
                fontSize: 23,
                fontWeight: FontWeight.w600,
                color: Color(0xFF4B2530),
              ),
              contentTextStyle: const TextStyle(
                fontFamily: 'NotoSans',
                fontSize: 15,
                height: 1.45,
                color: Color(0xFF4B2530),
              ),
              icon: const Icon(
                Icons.card_giftcard_rounded,
                color: Color(0xFF9A2034),
              ),
              title: const Text('God jul från Aveli!'),
              content: const Text(
                'Vem vill du lära dig något nytt med i jul? Bjud med två vänner till samma utbildning. Ni kan göra övningarna tillsammans och ses på de livelektioner som ingår.\n\nFram till och med nyårsafton får du tre presentkort och betalar för två.',
              ),
              actions: [
                TextButton(
                  style: TextButton.styleFrom(
                    foregroundColor: const Color(0xFF6B2838),
                  ),
                  onPressed: dismiss,
                  child: const Text('Tack, god jul!'),
                ),
                if (canBrowse)
                  FilledButton(
                    style: FilledButton.styleFrom(
                      backgroundColor: const Color(0xFF91243C),
                      foregroundColor: Colors.white,
                    ),
                    onPressed: () {
                      dismiss();
                      onBrowse();
                    },
                    child: const Text('Se alla specialerbjudanden'),
                  ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
