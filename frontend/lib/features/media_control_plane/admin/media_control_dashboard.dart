import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/admin/presentation/admin_shell.dart';
import 'package:aveli/features/media_control_plane/admin/media_control_plane_providers.dart';

class MediaControlDashboard extends ConsumerWidget {
  const MediaControlDashboard({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final health = ref.watch(mediaControlPlaneHealthProvider);
    final state = health.valueOrNull;

    return AdminShell(
      activeDestination: AdminShellDestination.mediaControl,
      title: 'Media Control',
      subtitle:
          'Canonical health, capabilities, and operator shortcuts for the media control plane.',
      statusChipLabel: state == null
          ? 'Media control sync pending'
          : _isNominalStatus(state.status)
          ? 'All systems nominal'
          : 'Media control needs attention',
      isNominal: state != null && _isNominalStatus(state.status),
      headerTrailing: IconButton(
        tooltip: 'Refresh media control plane',
        onPressed: () => ref.invalidate(mediaControlPlaneHealthProvider),
        icon: const Icon(Icons.refresh_rounded, color: Colors.white),
      ),
      childHandlesScrolling: true,
      child: RefreshIndicator(
        onRefresh: () async {
          ref.invalidate(mediaControlPlaneHealthProvider);
          await ref.read(mediaControlPlaneHealthProvider.future);
        },
        child: health.when(
          loading: () => _ScrollableBody(
            child: const Center(
              child: Padding(
                padding: EdgeInsets.symmetric(vertical: 120),
                child: CircularProgressIndicator(),
              ),
            ),
          ),
          error: (error, _) => _ScrollableBody(
            child: _ErrorState(
              message: AppFailure.from(error).message,
              onRetry: () => ref.invalidate(mediaControlPlaneHealthProvider),
            ),
          ),
          data: (state) => _ScrollableBody(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                _HeroCard(state: state),
                const SizedBox(height: 20),
                _SectionTitle(
                  icon: Icons.monitor_heart_outlined,
                  title: 'Status',
                  subtitle:
                      'Backend status, access level, and control-plane health checkpoints.',
                ),
                _StatusGrid(state: state),
                const SizedBox(height: 24),
                _SectionTitle(
                  icon: Icons.tune_outlined,
                  title: 'Controls',
                  subtitle:
                      'Shortcuts into the canonical routes that govern runtime state.',
                ),
                ...state.actions.map((action) => _ActionCard(action: action)),
                const SizedBox(height: 24),
                _SectionTitle(
                  icon: Icons.layers_outlined,
                  title: 'Capabilities',
                  subtitle:
                      'Runtime layers, upload services, and diagnostics exposed by the media control plane.',
                ),
                ...state.capabilities.map(
                  (capability) => _CapabilityCard(capability: capability),
                ),
                const SizedBox(height: 24),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _ScrollableBody extends StatelessWidget {
  const _ScrollableBody({required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context) {
    return ListView(
      physics: const AlwaysScrollableScrollPhysics(),
      padding: const EdgeInsets.fromLTRB(32, 0, 32, 32),
      children: [child],
    );
  }
}

class _HeroCard extends StatelessWidget {
  const _HeroCard({required this.state});

  final MediaControlPlaneHealthState state;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final statusColor = _statusColor(theme, state.status);
    final checkedAt = state.checkedAt == null
        ? 'No control-plane timestamp reported'
        : 'Last checked ${_formatCheckedAt(state.checkedAt!)}';

    return DecoratedBox(
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(28),
        gradient: LinearGradient(
          colors: [
            theme.colorScheme.primaryContainer.withValues(alpha: 0.92),
            theme.colorScheme.surface.withValues(alpha: 0.98),
          ],
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
        ),
        border: Border.all(
          color: theme.colorScheme.primary.withValues(alpha: 0.18),
        ),
        boxShadow: [
          BoxShadow(
            color: theme.colorScheme.shadow.withValues(alpha: 0.08),
            blurRadius: 24,
            offset: const Offset(0, 12),
          ),
        ],
      ),
      child: Padding(
        padding: const EdgeInsets.all(24),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Container(
                  width: 54,
                  height: 54,
                  decoration: BoxDecoration(
                    color: statusColor.withValues(alpha: 0.14),
                    borderRadius: BorderRadius.circular(18),
                  ),
                  child: Icon(
                    Icons.perm_media_outlined,
                    color: statusColor,
                    size: 28,
                  ),
                ),
                const SizedBox(width: 16),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        'Admin control for the media flow',
                        style: theme.textTheme.headlineSmall?.copyWith(
                          fontWeight: FontWeight.w800,
                        ),
                      ),
                      const SizedBox(height: 8),
                      Text(
                        'This surface is restricted to admins and aggregates status, shortcuts, and diagnostics for the media control plane.',
                        style: theme.textTheme.bodyMedium,
                      ),
                    ],
                  ),
                ),
              ],
            ),
            const SizedBox(height: 12),
            Text(
              checkedAt,
              style: theme.textTheme.bodySmall?.copyWith(
                color: theme.colorScheme.onSurfaceVariant,
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _StatusGrid extends StatelessWidget {
  const _StatusGrid({required this.state});

  final MediaControlPlaneHealthState state;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final cards = [
      _StatusCardData(
        icon: Icons.widgets_outlined,
        label: 'Capabilities',
        value: '${state.capabilities.length}',
        accent: theme.colorScheme.secondary,
      ),
      _StatusCardData(
        icon: Icons.touch_app_outlined,
        label: 'Shortcuts',
        value: '${state.actions.length}',
        accent: theme.colorScheme.tertiary,
      ),
    ];

    return LayoutBuilder(
      builder: (context, constraints) {
        final wide = constraints.maxWidth >= 720;
        return GridView.builder(
          shrinkWrap: true,
          physics: const NeverScrollableScrollPhysics(),
          itemCount: cards.length,
          gridDelegate: SliverGridDelegateWithFixedCrossAxisCount(
            crossAxisCount: wide ? 2 : 1,
            childAspectRatio: wide ? 2.5 : 3.4,
            crossAxisSpacing: 12,
            mainAxisSpacing: 12,
          ),
          itemBuilder: (context, index) => _StatusCard(data: cards[index]),
        );
      },
    );
  }
}

class _StatusCardData {
  const _StatusCardData({
    required this.icon,
    required this.label,
    required this.value,
    required this.accent,
  });

  final IconData icon;
  final String label;
  final String value;
  final Color accent;
}

class _StatusCard extends StatelessWidget {
  const _StatusCard({required this.data});

  final _StatusCardData data;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Row(
          children: [
            Container(
              width: 44,
              height: 44,
              decoration: BoxDecoration(
                color: data.accent.withValues(alpha: 0.12),
                borderRadius: BorderRadius.circular(14),
              ),
              child: Icon(data.icon, color: data.accent),
            ),
            const SizedBox(width: 14),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                mainAxisAlignment: MainAxisAlignment.center,
                children: [
                  Text(
                    data.label,
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: theme.colorScheme.onSurfaceVariant,
                    ),
                  ),
                  const SizedBox(height: 4),
                  Text(
                    data.value,
                    style: theme.textTheme.titleMedium?.copyWith(
                      fontWeight: FontWeight.w800,
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _ActionCard extends StatelessWidget {
  const _ActionCard({required this.action});

  final MediaControlActionState action;

  @override
  Widget build(BuildContext context) {
    return Card(
      child: ListTile(
        leading: const Icon(Icons.arrow_outward_rounded),
        title: Text(action.label),
        subtitle: Text(action.route),
        trailing: FilledButton(
          onPressed: () => context.go(action.route),
          child: const Text('Open'),
        ),
      ),
    );
  }
}

class _CapabilityCard extends StatelessWidget {
  const _CapabilityCard({required this.capability});

  final MediaControlCapabilityState capability;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final statusColor = _statusColor(theme, capability.status);
    return Card(
      child: ListTile(
        leading: Icon(Icons.layers_clear_outlined, color: statusColor),
        title: Text(capability.label),
      ),
    );
  }
}

class _SectionTitle extends StatelessWidget {
  const _SectionTitle({
    required this.icon,
    required this.title,
    required this.subtitle,
  });

  final IconData icon;
  final String title;
  final String subtitle;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(icon, color: theme.colorScheme.primary),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  title,
                  style: theme.textTheme.titleMedium?.copyWith(
                    fontWeight: FontWeight.w800,
                  ),
                ),
                const SizedBox(height: 4),
                Text(subtitle, style: theme.textTheme.bodySmall),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _ErrorState extends StatelessWidget {
  const _ErrorState({required this.message, required this.onRetry});

  final String message;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    return Center(
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 420),
        child: Card(
          child: Padding(
            padding: const EdgeInsets.all(20),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                const Icon(Icons.error_outline, size: 34),
                const SizedBox(height: 12),
                Text(
                  'Unable to load Media Control Plane.',
                  style: Theme.of(context).textTheme.titleMedium?.copyWith(
                    fontWeight: FontWeight.w700,
                  ),
                  textAlign: TextAlign.center,
                ),
                const SizedBox(height: 8),
                Text(message, textAlign: TextAlign.center),
                const SizedBox(height: 16),
                FilledButton.icon(
                  onPressed: onRetry,
                  icon: const Icon(Icons.refresh_rounded),
                  label: const Text('Try again'),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

Color _statusColor(ThemeData theme, String status) {
  switch (status.trim().toLowerCase()) {
    case 'ok':
    case 'ready':
      return const Color(0xFF227A4A);
    default:
      return theme.colorScheme.primary;
  }
}

bool _isNominalStatus(String status) {
  final normalized = status.trim().toLowerCase();
  return normalized == 'ok' || normalized == 'ready';
}

String _formatCheckedAt(DateTime value) {
  final local = value.toLocal();
  final month = local.month.toString().padLeft(2, '0');
  final day = local.day.toString().padLeft(2, '0');
  final hour = local.hour.toString().padLeft(2, '0');
  final minute = local.minute.toString().padLeft(2, '0');
  return '$day/$month ${local.year} $hour:$minute';
}
