import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/consent/consent_service.dart';

final consentIdentityBindingProvider = Provider<void>((ref) {
  ref.listen<({String? userId, bool hasToken})>(
    authControllerProvider.select(
      (state) => (userId: state.sessionUserId, hasToken: state.hasStoredToken),
    ),
    (previous, next) {
      final service = ref.read(consentServiceProvider.notifier);
      final userId = next.userId;
      if (userId != null && userId.isNotEmpty) {
        unawaited(service.adoptAccount(userId));
        return;
      }
      if (previous == null) return;
      if (next.hasToken) return;
      unawaited(service.releaseAccount());
    },
    fireImmediately: true,
  );
});
