import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/domain/models/entry_state.dart';

@immutable
class RouteSessionSnapshot {
  const RouteSessionSnapshot({
    required this.entryState,
    required this.isEntryStateLoading,
  });

  final EntryState? entryState;
  final bool isEntryStateLoading;

  bool get hasEntryState => entryState != null;
  bool get canEnterApp => entryState?.canEnterApp ?? false;
  bool get isAuthenticated => canEnterApp;
  String? get onboardingState => entryState?.onboardingState;
  bool get needsPayment => entryState?.needsPayment ?? false;
  bool get needsTierElection => entryState?.needsTierElection ?? false;
  bool get hasInvitationBeforeMembership =>
      entryState != null &&
      !entryState!.membershipActive &&
      entryState!.pendingInvitationCount > 0;
  bool get needsOnboarding => entryState?.needsOnboarding ?? false;
  bool get needsWelcome =>
      onboardingState == EntryOnboardingState.welcomePending;
  bool get needsCreateProfile =>
      needsOnboarding && onboardingState == EntryOnboardingState.incomplete;

  @override
  bool operator ==(Object other) {
    return other is RouteSessionSnapshot &&
        other.entryState == entryState &&
        other.isEntryStateLoading == isEntryStateLoading;
  }

  @override
  int get hashCode => Object.hash(entryState, isEntryStateLoading);
}

final routeSessionSnapshotProvider = Provider<RouteSessionSnapshot>((ref) {
  final authState = ref.watch(authControllerProvider);
  return RouteSessionSnapshot(
    entryState: authState.entryState,
    isEntryStateLoading: authState.isLoading,
  );
});

String entryStateRouteTarget(EntryState entryState) {
  if (!entryState.membershipActive && entryState.pendingInvitationCount > 0) {
    return RoutePath.invitations;
  }
  if (entryState.canEnterApp) {
    return RoutePath.home;
  }
  if (entryState.needsTierElection) return RoutePath.tierElection;
  if (entryState.needsPayment) {
    return RoutePath.checkoutMembership;
  }
  if (entryState.needsOnboarding &&
      entryState.onboardingState == EntryOnboardingState.incomplete) {
    return RoutePath.createProfile;
  }
  if (entryState.needsOnboarding &&
      entryState.onboardingState == EntryOnboardingState.welcomePending) {
    return RoutePath.welcome;
  }
  return RoutePath.login;
}
