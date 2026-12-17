import 'package:flutter/foundation.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/routing/route_media_policy.dart';
import 'package:aveli/core/routing/route_paths.dart';

import 'ambient_media_runtime_controller.dart';
import 'media_arbitration_controller.dart';

typedef AmbientMediaRenderBuilder =
    Widget Function(BuildContext context, AmbientMediaRuntimeState state);

final ambientMediaShellRenderBuilderProvider =
    Provider<AmbientMediaRenderBuilder?>((ref) => null);

String _ambientLifecycleValue(Object? value) {
  if (value == null) return 'null';
  if (value is String) {
    final escaped = value
        .replaceAll('\\', r'\\')
        .replaceAll('\r', r'\r')
        .replaceAll('\n', r'\n')
        .replaceAll('\t', r'\t')
        .replaceAll(' ', '_');
    return escaped.isEmpty ? '<empty>' : escaped;
  }
  return value.toString();
}

void _logAmbientMediaLifecycle(String event, Map<String, Object?> fields) {
  if (!kDebugMode) return;
  final details = fields.entries
      .map((entry) => '${entry.key}=${_ambientLifecycleValue(entry.value)}')
      .join(' ');
  debugPrint('[AveliEditorLifecycle] event=$event $details');
}

class AmbientMediaRoutePolicySync extends ConsumerStatefulWidget {
  const AmbientMediaRoutePolicySync({super.key, required this.child});

  final Widget child;

  @override
  ConsumerState<AmbientMediaRoutePolicySync> createState() =>
      _AmbientMediaRoutePolicySyncState();
}

class _AmbientMediaRoutePolicySyncState
    extends ConsumerState<AmbientMediaRoutePolicySync> {
  String? _lastRouteSignature;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _syncRoutePolicy();
  }

  @override
  void didUpdateWidget(covariant AmbientMediaRoutePolicySync oldWidget) {
    super.didUpdateWidget(oldWidget);
    _syncRoutePolicy();
  }

  void _syncRoutePolicy() {
    final state = _maybeRouteState(context);
    final committedUri = state == null ? _committedRouteUri(context) : null;
    final routeUri = state?.uri ?? committedUri;
    final signature = routeUri == null
        ? '<unknown>'
        : '${state?.name ?? ''}|${RoutePath.diagnosticLocation(routeUri.toString())}';
    if (signature == _lastRouteSignature) {
      return;
    }
    _lastRouteSignature = signature;
    _logAmbientMediaLifecycle(
      'ambient_media.route_policy_sync',
      <String, Object?>{
        'routeName': state?.name,
        'routeUri': RoutePath.diagnosticLocation(routeUri?.toString()),
        'routeKnown': routeUri != null,
      },
    );

    _seedInitialRoutePolicy(state);
    if (committedUri != null) {
      seedAmbientMediaRuntimeInitialRoutePolicy(committedUri.toString());
    }
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || _lastRouteSignature != signature) {
        return;
      }
      final controller = ref.read(
        ambientMediaRuntimeControllerProvider.notifier,
      );
      if (state == null) {
        final currentUri = _committedRouteUri(context);
        if (currentUri != null) {
          _logAmbientMediaLifecycle(
            'ambient_media.route_policy_apply',
            <String, Object?>{
              'applyMode': 'committedPath',
              'routeUri': RoutePath.diagnosticLocation(currentUri.toString()),
            },
          );
          controller.applyRoutePath(currentUri.toString());
          return;
        }
        _logAmbientMediaLifecycle(
          'ambient_media.route_policy_apply',
          const <String, Object?>{'applyMode': 'unknown', 'routeKnown': false},
        );
        controller.applyUnknownRoutePolicy();
        return;
      }
      final routeName = state.name;
      if (routeName != null && routeName.isNotEmpty) {
        _logAmbientMediaLifecycle(
          'ambient_media.route_policy_apply',
          <String, Object?>{
            'applyMode': 'name',
            'routeName': routeName,
            'routeUri': RoutePath.diagnosticLocation(state.uri.toString()),
          },
        );
        controller.applyRouteName(routeName);
        return;
      }
      _logAmbientMediaLifecycle(
        'ambient_media.route_policy_apply',
        <String, Object?>{
          'applyMode': 'path',
          'routeUri': RoutePath.diagnosticLocation(state.uri.toString()),
        },
      );
      controller.applyRoutePath(state.uri.toString());
    });
  }

  Uri? _committedRouteUri(BuildContext context) {
    final configuration = GoRouter.maybeOf(
      context,
    )?.routerDelegate.currentConfiguration;
    return configuration == null || configuration.isEmpty
        ? null
        : configuration.uri;
  }

  void _seedInitialRoutePolicy(GoRouterState? state) {
    if (state == null) {
      return;
    }
    final routeName = state.name;
    if (routeName != null && routeName.isNotEmpty) {
      seedAmbientMediaRuntimeInitialRouteNamePolicy(routeName);
      return;
    }
    seedAmbientMediaRuntimeInitialRoutePolicy(state.uri.toString());
  }

  GoRouterState? _maybeRouteState(BuildContext context) {
    try {
      return GoRouterState.of(context);
    } on Object {
      return null;
    }
  }

  void _handleAuthResetEpoch() {
    _lastRouteSignature = null;
    _syncRoutePolicy();
  }

  @override
  Widget build(BuildContext context) {
    ref.listen<int>(
      ambientMediaRuntimeControllerProvider.select(
        (boundary) => boundary.authResetEpoch,
      ),
      (previous, next) {
        if (previous == null || previous == next) {
          return;
        }
        _handleAuthResetEpoch();
      },
    );
    return widget.child;
  }
}

typedef AmbientMediaShellLayoutBuilder =
    Widget Function(BuildContext context, Widget body, Widget? ambientSlot);

class AmbientMediaShellHost extends ConsumerStatefulWidget {
  const AmbientMediaShellHost({
    super.key,
    required this.child,
    this.ambientBuilder,
    this.ambientMaxWidth = 860,
    this.ambientPadding = const EdgeInsets.fromLTRB(20, 8, 20, 10),
    this.layoutBuilder,
  });

  final Widget child;
  final AmbientMediaRenderBuilder? ambientBuilder;
  final double ambientMaxWidth;
  final EdgeInsetsGeometry ambientPadding;
  final AmbientMediaShellLayoutBuilder? layoutBuilder;

  @override
  ConsumerState<AmbientMediaShellHost> createState() =>
      _AmbientMediaShellHostState();
}

class _AmbientMediaShellHostState extends ConsumerState<AmbientMediaShellHost> {
  String? _lastShellSignature;

  @override
  Widget build(BuildContext context) {
    final runtime = _effectiveRuntimeForRoute(
      ref.watch(ambientMediaRuntimeStateProvider),
    );
    final arbitration = ref.watch(mediaArbitrationControllerProvider);
    final builder =
        widget.ambientBuilder ??
        ref.watch(ambientMediaShellRenderBuilderProvider);
    final ambient = runtime.canRender ? builder?.call(context, runtime) : null;
    final activeClaim = arbitration.activeClaim;
    final signature = <Object?>[
      runtime.canRender,
      ambient != null,
      runtime.canPlayAmbient,
      runtime.isSuspended,
      runtime.isSuppressed,
      runtime.shouldDispose,
      runtime.authAllowsRuntime,
      runtime.authResetEpoch,
      runtime.routePolicy.policyClass.name,
      runtime.routePolicy.disposition.name,
      runtime.arbitrationPermission.name,
      arbitration.claims.length,
      activeClaim?.id,
      activeClaim?.domain.name,
      activeClaim?.owner,
    ].join('|');
    if (_lastShellSignature != signature) {
      _lastShellSignature = signature;
      _logAmbientMediaLifecycle(
        'ambient_media.shell_transition',
        <String, Object?>{
          'canRender': runtime.canRender,
          'bodyWrappedWithAmbientSlot': true,
          'ambientVisible': ambient != null,
          'canPlayAmbient': runtime.canPlayAmbient,
          'isSuspended': runtime.isSuspended,
          'isSuppressed': runtime.isSuppressed,
          'shouldDispose': runtime.shouldDispose,
          'authAllowsRuntime': runtime.authAllowsRuntime,
          'authResetEpoch': runtime.authResetEpoch,
          'routePolicyClass': runtime.routePolicy.policyClass.name,
          'routeDisposition': runtime.routePolicy.disposition.name,
          'arbitrationPermission': runtime.arbitrationPermission.name,
          'claimCount': arbitration.claims.length,
          'activeClaimId': activeClaim?.id,
          'activeClaimDomain': activeClaim?.domain.name,
          'activeClaimOwner': activeClaim?.owner,
        },
      );
    }

    final layoutBuilder = widget.layoutBuilder;
    final padding = widget.ambientPadding.resolve(Directionality.of(context));
    final ambientSlot = ambient == null
        ? null
        : layoutBuilder != null
        ? Padding(
            padding: EdgeInsets.only(left: padding.left, right: padding.right),
            child: Align(
              alignment: Alignment.topCenter,
              child: ConstrainedBox(
                constraints: BoxConstraints(maxWidth: widget.ambientMaxWidth),
                child: Listener(
                  behavior: HitTestBehavior.opaque,
                  child: Padding(
                    padding: EdgeInsets.only(
                      top: padding.top,
                      bottom: padding.bottom,
                    ),
                    child: ambient,
                  ),
                ),
              ),
            ),
          )
        : Padding(
            padding: widget.ambientPadding,
            child: Align(
              alignment: Alignment.topCenter,
              child: ConstrainedBox(
                constraints: BoxConstraints(maxWidth: widget.ambientMaxWidth),
                child: ambient,
              ),
            ),
          );
    if (layoutBuilder != null) {
      return layoutBuilder(context, widget.child, ambientSlot);
    }
    return Column(
      children: [
        if (ambientSlot != null) ambientSlot,
        Expanded(child: widget.child),
      ],
    );
  }

  AmbientMediaRuntimeState _effectiveRuntimeForRoute(
    AmbientMediaRuntimeState runtime,
  ) {
    final state = _maybeRouteState(context);
    if (state == null) {
      return runtime;
    }
    final routePolicy = _routePolicyForState(state);
    if (routePolicy == runtime.routePolicy) {
      return runtime;
    }
    return AmbientMediaRuntimeState(
      routePolicy: routePolicy,
      arbitrationPermission: runtime.arbitrationPermission,
      authAllowsRuntime: runtime.authAllowsRuntime,
      authResetEpoch: runtime.authResetEpoch,
    );
  }

  RouteMediaPolicy _routePolicyForState(GoRouterState state) {
    final routeName = state.name;
    if (routeName != null && routeName.isNotEmpty) {
      return resolveRouteMediaPolicyByName(routeName);
    }
    return resolveRouteMediaPolicy(state.uri.toString());
  }

  GoRouterState? _maybeRouteState(BuildContext context) {
    try {
      return GoRouterState.of(context);
    } on Object {
      return null;
    }
  }
}
