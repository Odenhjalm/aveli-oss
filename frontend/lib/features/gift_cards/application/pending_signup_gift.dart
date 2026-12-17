import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/auth/auth_controller.dart';

class PendingSignupGift {
  const PendingSignupGift({
    required this.code,
    required this.registeredUserId,
    required this.sessionGeneration,
  });

  final String code;
  final String registeredUserId;
  final int sessionGeneration;
}

class PendingSignupGiftController extends StateNotifier<PendingSignupGift?> {
  PendingSignupGiftController() : super(null);

  void store({
    required String code,
    required String registeredUserId,
    required int sessionGeneration,
  }) {
    if (code.trim().isEmpty || registeredUserId.trim().isEmpty) {
      clear();
      return;
    }
    state = PendingSignupGift(
      code: code.trim(),
      registeredUserId: registeredUserId,
      sessionGeneration: sessionGeneration,
    );
  }

  String? takeFor(String userId, {required int sessionGeneration}) {
    final pending = state;
    clear();
    if (pending?.registeredUserId != userId ||
        pending?.sessionGeneration != sessionGeneration) {
      return null;
    }
    return pending?.code;
  }

  void retainFor({
    required String? userId,
    required int sessionGeneration,
    required bool hasToken,
  }) {
    final pending = state;
    if (pending != null &&
        (!hasToken ||
            pending.registeredUserId != userId ||
            pending.sessionGeneration != sessionGeneration)) {
      clear();
    }
  }

  void clear() {
    if (state != null) state = null;
  }
}

final pendingSignupGiftProvider =
    StateNotifierProvider<PendingSignupGiftController, PendingSignupGift?>((
      ref,
    ) {
      final controller = PendingSignupGiftController();
      ref.listen<AuthState>(authControllerProvider, (_, next) {
        controller.retainFor(
          userId: next.sessionUserId ?? next.profile?.id,
          sessionGeneration: next.sessionGeneration,
          hasToken: next.hasStoredToken,
        );
      });
      return controller;
    });
