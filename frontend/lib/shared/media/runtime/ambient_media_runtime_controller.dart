import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/routing/route_media_policy.dart';
import 'package:aveli/shared/media/runtime/media_arbitration_controller.dart';

final ambientMediaRuntimeAuthGateProvider = Provider<bool>((ref) => false);

RouteMediaPolicy? _ambientMediaRuntimeInitialRoutePolicySeed;

void seedAmbientMediaRuntimeInitialRoutePolicy(String location) {
  _ambientMediaRuntimeInitialRoutePolicySeed = resolveRouteMediaPolicy(
    location,
  );
}

void seedAmbientMediaRuntimeInitialRouteNamePolicy(String routeName) {
  _ambientMediaRuntimeInitialRoutePolicySeed = resolveRouteMediaPolicyByName(
    routeName,
  );
}

void clearAmbientMediaRuntimeInitialRoutePolicySeed() {
  _ambientMediaRuntimeInitialRoutePolicySeed = null;
}

class AmbientMediaRuntimeBoundaryState {
  const AmbientMediaRuntimeBoundaryState({
    this.routePolicy = routeMediaUnknownDisposePolicy,
    this.authResetEpoch = 0,
  });

  final RouteMediaPolicy routePolicy;
  final int authResetEpoch;

  AmbientMediaRuntimeBoundaryState copyWith({
    RouteMediaPolicy? routePolicy,
    int? authResetEpoch,
  }) {
    return AmbientMediaRuntimeBoundaryState(
      routePolicy: routePolicy ?? this.routePolicy,
      authResetEpoch: authResetEpoch ?? this.authResetEpoch,
    );
  }
}

class AmbientMediaRuntimeState {
  const AmbientMediaRuntimeState({
    required this.routePolicy,
    required this.arbitrationPermission,
    required this.authAllowsRuntime,
    required this.authResetEpoch,
  });

  final RouteMediaPolicy routePolicy;
  final AmbientPlaybackPermission arbitrationPermission;
  final bool authAllowsRuntime;
  final int authResetEpoch;

  AmbientPlaybackPermission get playbackPermission {
    if (!authAllowsRuntime) {
      return AmbientPlaybackPermission.disposed;
    }
    if (routePolicy.disposesAmbient) {
      return AmbientPlaybackPermission.disposed;
    }
    if (routePolicy.suppressesAmbient) {
      return AmbientPlaybackPermission.suppressed;
    }
    return arbitrationPermission;
  }

  bool get canRender {
    return routePolicy.allowsAmbientRendering &&
        playbackPermission != AmbientPlaybackPermission.disposed &&
        playbackPermission != AmbientPlaybackPermission.suppressed;
  }

  bool get canPlayAmbient =>
      playbackPermission == AmbientPlaybackPermission.allowed;

  bool get isSuspended =>
      playbackPermission == AmbientPlaybackPermission.suspended;

  bool get isSuppressed =>
      playbackPermission == AmbientPlaybackPermission.suppressed;

  bool get shouldDispose =>
      playbackPermission == AmbientPlaybackPermission.disposed;

  @override
  bool operator ==(Object other) {
    if (identical(this, other)) {
      return true;
    }
    return other is AmbientMediaRuntimeState &&
        other.routePolicy == routePolicy &&
        other.arbitrationPermission == arbitrationPermission &&
        other.authAllowsRuntime == authAllowsRuntime &&
        other.authResetEpoch == authResetEpoch;
  }

  @override
  int get hashCode => Object.hash(
    routePolicy,
    arbitrationPermission,
    authAllowsRuntime,
    authResetEpoch,
  );
}

final ambientMediaRuntimeControllerProvider =
    NotifierProvider<
      AmbientMediaRuntimeController,
      AmbientMediaRuntimeBoundaryState
    >(AmbientMediaRuntimeController.new);

final ambientMediaRuntimeStateProvider = Provider<AmbientMediaRuntimeState>((
  ref,
) {
  final boundary = ref.watch(ambientMediaRuntimeControllerProvider);
  final arbitration = ref.watch(mediaArbitrationControllerProvider);
  final authAllowsRuntime = ref.watch(ambientMediaRuntimeAuthGateProvider);
  return AmbientMediaRuntimeState(
    routePolicy: boundary.routePolicy,
    arbitrationPermission: arbitration.ambientPermission,
    authAllowsRuntime: authAllowsRuntime,
    authResetEpoch: boundary.authResetEpoch,
  );
});

class AmbientMediaRuntimeController
    extends Notifier<AmbientMediaRuntimeBoundaryState> {
  @override
  AmbientMediaRuntimeBoundaryState build() {
    return AmbientMediaRuntimeBoundaryState(
      routePolicy:
          _ambientMediaRuntimeInitialRoutePolicySeed ??
          routeMediaUnknownDisposePolicy,
    );
  }

  void applyRoutePath(String location) {
    applyRoutePolicy(resolveRouteMediaPolicy(location));
  }

  void applyRouteName(String routeName) {
    applyRoutePolicy(resolveRouteMediaPolicyByName(routeName));
  }

  void applyRoutePolicy(RouteMediaPolicy routePolicy) {
    if (state.routePolicy == routePolicy) {
      return;
    }
    state = state.copyWith(routePolicy: routePolicy);
  }

  void applyUnknownRoutePolicy() {
    applyRoutePolicy(routeMediaUnknownDisposePolicy);
  }

  void disposeForAuthLoss() {
    state = state.copyWith(
      routePolicy: routeMediaPublicPreAuthDisposePolicy,
      authResetEpoch: state.authResetEpoch + 1,
    );
  }
}
