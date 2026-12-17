import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/features/courses/application/course_providers.dart';
import 'package:aveli/features/courses/data/courses_repository.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';

class CourseIntroSelectionPage extends ConsumerWidget {
  const CourseIntroSelectionPage({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final asyncSelectionState = ref.watch(introSelectionStateProvider);
    return AppScaffold(
      title: 'Introduktionskurs',
      showHomeAction: false,
      body: Center(
        child: asyncSelectionState.when(
          loading: () => const CircularProgressIndicator(),
          data: (selectionState) => _stateCard(context, selectionState),
          error: (error, _) => _IntroSelectionMessageCard(
            icon: Icons.error_outline,
            heading: _messageForError(error),
            body:
                'Försök igen om en stund — hör av dig till oss om det inte '
                'löser sig.',
            primaryLabel: 'Till startsidan',
            onPrimary: () => context.goNamed(AppRoute.landingRoot),
          ),
        ),
      ),
    );
  }

  Widget _stateCard(
    BuildContext context,
    IntroSelectionStateData selectionState,
  ) {
    if (selectionState.selectionLocked) {
      return _lockedCard(context, selectionState);
    }
    if (selectionState.eligibleCourses.isEmpty) {
      return _IntroSelectionMessageCard(
        icon: Icons.hourglass_empty,
        heading: 'Ingen ny introduktionskurs att välja just nu',
        body:
            'Det finns ingen öppen introduktionskurs som du inte redan går. '
            'Kom tillbaka lite senare.',
        primaryLabel: 'Till startsidan',
        onPrimary: () => context.goNamed(AppRoute.landingRoot),
      );
    }
    return _IntroSelectionMessageCard(
      icon: Icons.auto_stories_rounded,
      heading: 'Välj en ny introduktionskurs',
      body:
          'Du väljer själv vilken introduktionskurs du vill gå. '
          'I katalogen ser du alla som är öppna för dig.',
      primaryLabel: 'Öppna kurskatalogen',
      onPrimary: () => context.pushNamed(AppRoute.courseCatalog),
    );
  }

  Widget _lockedCard(
    BuildContext context,
    IntroSelectionStateData selectionState,
  ) {
    final activeCourse = selectionState.activeIntroCourse;
    final title = activeCourse?.courseTitle?.trim();
    final slug = activeCourse?.courseSlug?.trim();
    final availableAt = activeCourse?.selectionAvailableAt;

    final buffer = StringBuffer();
    if (title != null && title.isNotEmpty) {
      buffer.write('Du har redan börjat introduktionskursen $title. ');
    } else {
      buffer.write('Du har redan börjat en introduktionskurs. ');
    }
    buffer.write(
      'Du kan välja en ny introduktionskurs när den är klar',
    );
    if (availableAt != null) {
      buffer.write(' — senast den ${_formatSwedishDate(availableAt)}');
    }
    buffer.write('.');

    return _IntroSelectionMessageCard(
      icon: Icons.task_alt_rounded,
      heading: 'Du har redan börjat en introduktionskurs',
      body: buffer.toString(),
      primaryLabel: slug != null && slug.isNotEmpty ? 'Fortsätt kursen' : null,
      onPrimary: slug != null && slug.isNotEmpty
          ? () => context.goNamed(
              AppRoute.course,
              pathParameters: {'slug': slug},
            )
          : null,
      secondaryLabel: 'Till startsidan',
      onSecondary: () => context.goNamed(AppRoute.landingRoot),
    );
  }

  String _messageForError(Object error) {
    final failure = AppFailure.from(error);
    switch (failure.kind) {
      case AppFailureKind.network:
      case AppFailureKind.timeout:
        return 'Kursvalet kunde inte laddas. Kontrollera uppkopplingen och försök igen.';
      case AppFailureKind.notFound:
      case AppFailureKind.unauthorized:
      case AppFailureKind.server:
      case AppFailureKind.validation:
      case AppFailureKind.configuration:
      case AppFailureKind.unexpected:
        return 'Kursvalet kunde inte laddas just nu.';
    }
  }
}

const List<String> _swedishMonths = [
  'januari',
  'februari',
  'mars',
  'april',
  'maj',
  'juni',
  'juli',
  'augusti',
  'september',
  'oktober',
  'november',
  'december',
];

String _formatSwedishDate(DateTime timestamp) {
  final local = timestamp.toLocal();
  return '${local.day} ${_swedishMonths[local.month - 1]} ${local.year}';
}

class _IntroSelectionMessageCard extends StatelessWidget {
  const _IntroSelectionMessageCard({
    required this.icon,
    required this.heading,
    required this.body,
    this.primaryLabel,
    this.onPrimary,
    this.secondaryLabel,
    this.onSecondary,
  });

  final IconData icon;
  final String heading;
  final String body;
  final String? primaryLabel;
  final VoidCallback? onPrimary;
  final String? secondaryLabel;
  final VoidCallback? onSecondary;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colorScheme = theme.colorScheme;
    return SingleChildScrollView(
      padding: const EdgeInsets.all(24),
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 440),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(icon, size: 42, color: colorScheme.primary),
            const SizedBox(height: 12),
            Text(
              heading,
              textAlign: TextAlign.center,
              style: theme.textTheme.titleLarge?.copyWith(
                color: colorScheme.onSurface,
                fontWeight: FontWeight.w800,
              ),
            ),
            const SizedBox(height: 10),
            Text(
              body,
              textAlign: TextAlign.center,
              style: theme.textTheme.bodyMedium?.copyWith(
                color: colorScheme.onSurface,
              ),
            ),
            if (primaryLabel != null && onPrimary != null) ...[
              const SizedBox(height: 22),
              GradientButton.icon(
                onPressed: onPrimary,
                icon: const Icon(Icons.arrow_forward_rounded, size: 22),
                label: Text(
                  primaryLabel!,
                  style: const TextStyle(fontWeight: FontWeight.w800),
                ),
                borderRadius: BorderRadius.circular(12),
                padding: const EdgeInsets.symmetric(
                  horizontal: 18,
                  vertical: 12,
                ),
              ),
            ],
            if (secondaryLabel != null && onSecondary != null) ...[
              const SizedBox(height: 12),
              TextButton(
                onPressed: onSecondary,
                child: Text(secondaryLabel!),
              ),
            ],
          ],
        ),
      ),
    );
  }
}
