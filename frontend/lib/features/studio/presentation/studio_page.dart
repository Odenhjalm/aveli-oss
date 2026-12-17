import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/glass_card.dart';
import 'package:aveli/shared/widgets/hero_background.dart';
import 'package:aveli/features/studio/application/studio_providers.dart';
import 'package:aveli/features/studio/data/studio_repository.dart';
import 'package:aveli/features/studio/presentation/teacher_home_page.dart';

class StudioPage extends ConsumerWidget {
  const StudioPage({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final authState = ref.watch(authControllerProvider);
    if (!authState.canEnterApp) {
      return const AppScaffold(
        title: 'Studio',
        body: Center(
          child: Text(
            'Studio är inte tillgängligt för ditt konto just nu. '
            'Gå tillbaka för att fortsätta.',
          ),
        ),
      );
    }

    final statusAsync = ref.watch(studioStatusProvider);
    return statusAsync.when(
      loading: () => const AppScaffold(
        title: 'Studio',
        body: Center(child: CircularProgressIndicator()),
      ),
      error: (_, _) => const AppScaffold(
        title: 'Studio',
        body: Center(
          child: Text(
            'Studio kunde inte öppnas. '
            'Gå tillbaka och försök igen om en stund.',
          ),
        ),
      ),
      data: (status) {
        if (status.isTeacher) {
          final sessionKey =
              authState.sessionScope.cacheKey ?? 'anonymous-teacher';
          return TeacherHomeScreen(
            key: ValueKey<String>('teacher-home-screen:$sessionKey'),
          );
        }
        return _StudioApplyView(status: status);
      },
    );
  }
}

class _StudioApplyView extends StatelessWidget {
  const _StudioApplyView({required this.status});

  final StudioStatus status;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final message = status.hasApplication
        ? 'Din ansökan behandlas. Du behöver inte göra något just nu. '
              'Studio öppnas när ansökan är klar.'
        : 'Studio är till för lärare. Kontakta den som ansvarar för ditt '
              'konto om du behöver tillgång.';

    return AppScaffold(
      title: 'Studio',
      extendBodyBehindAppBar: true,
      transparentAppBar: true,
      background: const HeroBackground(opacity: 0.72),
      body: Align(
        alignment: Alignment.topCenter,
        child: Padding(
          padding: const EdgeInsets.fromLTRB(16, 100, 16, 16),
          child: GlassCard(
            padding: const EdgeInsets.all(24),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'Studio är inte tillgängligt ännu',
                  style: t.titleLarge?.copyWith(fontWeight: FontWeight.w800),
                ),
                const SizedBox(height: 8),
                Text(message),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
