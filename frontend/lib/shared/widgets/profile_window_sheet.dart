import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart'
    show SurfaceTextBundle;
import 'package:aveli/features/community/application/profile_window_providers.dart';
import 'package:aveli/features/community/data/profile_window_model.dart';
import 'package:aveli/features/community/data/profile_window_api.dart';
import 'package:aveli/shared/widgets/app_avatar.dart';

Future<void> showProfileWindow(BuildContext context, {required String userId}) {
  ProviderScope.containerOf(
    context,
    listen: false,
  ).invalidate(profileWindowProvider(userId));
  var closing = false;
  return showModalBottomSheet<void>(
    context: context,
    isScrollControlled: true,
    useSafeArea: true,
    builder: (sheetContext) => ProfileWindowSheet(
      userId: userId,
      onClose: () {
        final route = ModalRoute.of(sheetContext);
        if (closing || route?.isCurrent != true) return;
        closing = true;
        Navigator.of(sheetContext).pop();
      },
    ),
  );
}

class ProfileWindowTrigger extends ConsumerStatefulWidget {
  const ProfileWindowTrigger({
    super.key,
    required this.userId,
    required this.child,
    this.semanticLabel,
  });

  final String userId;
  final Widget child;
  final String? semanticLabel;

  static Widget maybe({
    required String? userId,
    required Widget child,
    String? semanticLabel,
  }) {
    if (userId == null || userId.trim().isEmpty) {
      return child;
    }
    return ProfileWindowTrigger(
      userId: userId,
      semanticLabel: semanticLabel,
      child: child,
    );
  }

  @override
  ConsumerState<ProfileWindowTrigger> createState() =>
      _ProfileWindowTriggerState();
}

class _ProfileWindowTriggerState extends ConsumerState<ProfileWindowTrigger> {
  final _focusNode = FocusNode();
  bool _focused = false;
  bool _opening = false;

  Future<void> _open() async {
    final owner = ref.read(authSessionScopeProvider).cacheKey;
    if (_opening ||
        owner == null ||
        !ref.read(profileWindowAvailableProvider)) {
      return;
    }
    final route = ModalRoute.of(context);
    final subject = widget.userId;
    _opening = true;
    try {
      await showProfileWindow(context, userId: widget.userId);
    } finally {
      _opening = false;
      if (mounted &&
          widget.userId == subject &&
          ref.read(authSessionScopeProvider).cacheKey == owner &&
          ref.read(profileWindowAvailableProvider) &&
          (route == null || route.isCurrent)) {
        _focusNode.requestFocus();
      }
    }
  }

  @override
  void dispose() {
    _focusNode.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (!ref.watch(profileWindowAvailableProvider)) {
      return widget.child;
    }
    return Semantics(
      container: true,
      button: true,
      label: widget.semanticLabel,
      child: DecoratedBox(
        key: ValueKey<String>(
          'profile-window-focus-background-${widget.userId}',
        ),
        decoration: BoxDecoration(
          shape: BoxShape.circle,
          boxShadow: _focused
              ? const [BoxShadow(color: Colors.white, spreadRadius: 2)]
              : null,
        ),
        child: DecoratedBox(
          key: ValueKey<String>('profile-window-focus-${widget.userId}'),
          position: DecorationPosition.foreground,
          decoration: BoxDecoration(
            shape: BoxShape.circle,
            border: _focused ? Border.all(color: Colors.black, width: 2) : null,
          ),
          child: InkWell(
            key: ValueKey<String>('profile-window-trigger-${widget.userId}'),
            focusNode: _focusNode,
            onFocusChange: (focused) => setState(() => _focused = focused),
            customBorder: const CircleBorder(),
            onTap: _open,
            child: ExcludeSemantics(child: widget.child),
          ),
        ),
      ),
    );
  }
}

class ProfileWindowSheet extends ConsumerWidget {
  const ProfileWindowSheet({
    super.key,
    required this.userId,
    required this.onClose,
  });

  final String userId;
  final VoidCallback onClose;

  void _retry(WidgetRef ref) {
    if (ref.read(assessmentPresentationTextsProvider).hasError) {
      ref.invalidate(assessmentPresentationTextsProvider);
    }
    ref.invalidate(profileWindowProvider(userId));
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final async = ref.watch(profileWindowProvider(userId));
    final neutral = ref.watch(assessmentPresentationTextsProvider).valueOrNull;
    return SafeArea(
      child: Padding(
        padding: const EdgeInsets.fromLTRB(20, 20, 20, 24),
        child: async.when(
          skipLoadingOnRefresh: false,
          skipLoadingOnReload: false,
          skipError: false,
          loading: () => _ProfileWindowRecovery(
            text: neutral,
            loading: true,
            onClose: onClose,
          ),
          error: (error, _) => error is ProfileWindowUnavailable
              ? _ProfileWindowRecovery(
                  text: neutral,
                  unavailable: error,
                  onClose: onClose,
                )
              : _ProfileWindowRecovery(
                  text: neutral,
                  onRetry: () => _retry(ref),
                  onClose: onClose,
                ),
          data: (window) => ProfileWindowBody(
            window: window,
            onClose: onClose,
            onRetry: () => _retry(ref),
            recoveryText: neutral,
          ),
        ),
      ),
    );
  }
}

class _ProfileWindowRecovery extends StatelessWidget {
  const _ProfileWindowRecovery({
    required this.text,
    required this.onClose,
    this.loading = false,
    this.unavailable,
    this.onRetry,
  });

  final SurfaceTextBundle? text;
  final bool loading;
  final ProfileWindowUnavailable? unavailable;
  final VoidCallback? onRetry;
  final VoidCallback onClose;

  @override
  Widget build(BuildContext context) {
    final body =
        unavailable?.body ??
        text?.textOrNull(
          unavailable != null
              ? ProfileWindowTextIds.unavailable
              : loading
              ? ProfileWindowTextIds.loading
              : ProfileWindowTextIds.loadFailed,
        );
    final close =
        unavailable?.close ?? text?.textOrNull(ProfileWindowTextIds.close);
    final retry = text?.textOrNull(ProfileWindowTextIds.retry);
    return Column(
      key: ValueKey(
        unavailable != null
            ? 'profile-window-unavailable'
            : loading
            ? 'profile-window-loading'
            : 'profile-window-error',
      ),
      mainAxisSize: MainAxisSize.min,
      children: [
        if (loading)
          const CircularProgressIndicator()
        else
          const Icon(Icons.cloud_off_outlined),
        if (body != null) ...[const SizedBox(height: 12), Text(body)],
        const SizedBox(height: 16),
        if (!loading && onRetry != null)
          if (retry == null)
            IconButton(
              key: const ValueKey('profile-window-retry'),
              onPressed: onRetry,
              icon: const Icon(Icons.refresh),
            )
          else
            TextButton(
              key: const ValueKey('profile-window-retry'),
              onPressed: onRetry,
              child: Text(retry),
            ),
        if (close == null)
          IconButton(
            key: const ValueKey('profile-window-close'),
            onPressed: onClose,
            icon: const Icon(Icons.close),
          )
        else
          TextButton(
            key: const ValueKey('profile-window-close'),
            onPressed: onClose,
            child: Text(close),
          ),
      ],
    );
  }
}

class ProfileWindowBody extends StatelessWidget {
  const ProfileWindowBody({
    super.key,
    required this.window,
    required this.onClose,
    this.onRetry,
    this.recoveryText,
  });

  final ProfileWindow window;
  final VoidCallback onClose;
  final VoidCallback? onRetry;
  final SurfaceTextBundle? recoveryText;

  @override
  Widget build(BuildContext context) {
    final text = window.text;
    if (!window.hasRequiredPresentation) {
      return _ProfileWindowRecovery(
        text: recoveryText,
        onClose: onClose,
        onRetry: onRetry,
      );
    }
    final t = Theme.of(context).textTheme;
    final displayName = window.displayName;
    final bio = window.bio;
    final badges = window.badges;
    return SingleChildScrollView(
      key: const ValueKey<String>('profile-window'),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              AppAvatar(url: window.photoUrl, size: 64),
              const SizedBox(width: 16),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    if (displayName != null)
                      Text(
                        displayName,
                        key: const ValueKey<String>('profile-window-name'),
                        style: t.titleLarge?.copyWith(
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                    if (bio != null && bio.isNotEmpty) ...[
                      const SizedBox(height: 6),
                      Text(
                        bio,
                        key: const ValueKey<String>('profile-window-bio'),
                        style: t.bodyMedium,
                      ),
                    ],
                  ],
                ),
              ),
            ],
          ),
          if (window.selfView) ...[
            const SizedBox(height: 12),
            Text(
              text.text(ProfileWindowTextIds.selfHint),
              key: const ValueKey<String>('profile-window-self-hint'),
              style: t.bodySmall,
            ),
          ],
          if (window.teacher != null) ...[
            const SizedBox(height: 16),
            Text(
              text.text(ProfileWindowTextIds.teacherTitle),
              key: const ValueKey<String>('profile-window-teacher'),
              style: t.titleSmall?.copyWith(fontWeight: FontWeight.w700),
            ),
          ],
          if (badges != null && badges.isNotEmpty) ...[
            const SizedBox(height: 16),
            Text(
              text.text(ProfileWindowTextIds.badgesTitle),
              key: const ValueKey<String>('profile-window-badges'),
              style: t.titleSmall?.copyWith(fontWeight: FontWeight.w700),
            ),
            for (final badge in badges) ...[
              const SizedBox(height: 6),
              Row(
                key: ValueKey('profile-window-badge-${badge.stableKey}'),
                children: [
                  Icon(
                    badge.kind.wire == 'diploma'
                        ? Icons.workspace_premium_rounded
                        : Icons.check_circle_rounded,
                    size: 18,
                  ),
                  const SizedBox(width: 8),
                  Expanded(child: Text(badge.label, style: t.bodyMedium)),
                ],
              ),
            ],
          ],
          const SizedBox(height: 20),
          Align(
            alignment: Alignment.centerRight,
            child: TextButton(
              key: const ValueKey<String>('profile-window-close'),
              onPressed: onClose,
              child: Text(text.text(ProfileWindowTextIds.close)),
            ),
          ),
        ],
      ),
    );
  }
}
