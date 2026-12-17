import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/studio/application/studio_assessment_providers.dart';
import 'package:aveli/features/studio/application/studio_providers.dart';
import 'package:aveli/features/studio/presentation/studio_assessment_async.dart';
import 'package:aveli/features/studio/presentation/studio_assessment_window_page.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/glass_card.dart';

String redirectLegacyAssessmentWindow(
  BuildContext context,
  GoRouterState state,
) => RoutePath.diplomaWorkspace(
  courseId: state.pathParameters['courseId'],
  review: state.uri.queryParameters['assessment_id'],
);

class StudioDiplomeringPage extends ConsumerWidget {
  const StudioDiplomeringPage({
    super.key,
    this.familyId,
    this.courseId,
    this.area,
    this.reviewId,
    this.courseTitle,
  });

  final String? familyId;
  final String? courseId;
  final String? area;
  final String? reviewId;
  final String? courseTitle;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final family = familyId;
    final course = courseId;
    final section = switch (area) {
      'steg' => StudioAssessmentArea.step,
      'slutprov' => StudioAssessmentArea.family,
      _ => StudioAssessmentArea.combined,
    };
    return AppScaffold(
      title: 'Diplomering',
      showHomeAction: false,
      maxContentWidth: 900,
      onBack: () {
        if (context.canPop()) {
          context.pop();
        } else if (course != null) {
          final id = ref
              .read(studioCourseAssessmentsProvider(course))
              .valueOrNull
              ?.courseFamilyId;
          context.go(RoutePath.diplomaWorkspace(familyId: id ?? family));
        } else {
          context.go(
            family == null ? RoutePath.studio : RoutePath.studioDiplomering,
          );
        }
      },
      body: ListView(
        key: PageStorageKey(
          'diplomering-${family ?? ""}-${course ?? ""}-${area ?? ""}',
        ),
        padding: const EdgeInsets.all(16),
        children: [
          if (course != null)
            _Editor(
              courseId: course,
              courseTitle: courseTitle,
              area: section,
              reviewId: reviewId,
            )
          else if (family != null)
            _Education(familyId: family)
          else
            ref
                .watch(studioCourseFamiliesProvider)
                .when(
                  loading: () =>
                      const Center(child: CircularProgressIndicator()),
                  error: (error, _) => StudioAsyncState(
                    loading: false,
                    error: error,
                    onRetry: () => ref.invalidate(studioCourseFamiliesProvider),
                  ),
                  data: (families) => Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      Text(
                        'Mina utbildningar',
                        style: Theme.of(context).textTheme.headlineSmall,
                      ),
                      if (families.isEmpty)
                        const Padding(
                          padding: EdgeInsets.only(top: 16),
                          child: Text('Du har inga utbildningar ännu.'),
                        ),
                      for (final family in families)
                        _OverviewTile(
                          title: family.name,
                          icon: Icons.collections_bookmark_outlined,
                          onTap: () => context.push(
                            RoutePath.diplomaWorkspace(familyId: family.id),
                          ),
                        ),
                    ],
                  ),
                ),
        ],
      ),
    );
  }
}

class _Education extends ConsumerWidget {
  const _Education({required this.familyId});
  final String familyId;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final provider = studioDiplomaOverviewProvider(familyId);
    return ref
        .watch(provider)
        .when(
          loading: () => const Center(child: CircularProgressIndicator()),
          error: (error, _) => StudioAsyncState(
            loading: false,
            error: error,
            onRetry: () => ref.invalidate(provider),
          ),
          data: (view) => Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(
                view.title,
                style: Theme.of(context).textTheme.headlineSmall,
              ),
              if (view.entries.isEmpty)
                Padding(
                  padding: const EdgeInsets.only(top: 16),
                  child: Text(view.emptyText),
                ),
              for (final entry in view.entries)
                _OverviewTile(
                  title: entry.title,
                  details: entry.detail,
                  icon: entry.familyEditor
                      ? Icons.school_outlined
                      : Icons.quiz_outlined,
                  onTap: () async {
                    await context.push(
                      RoutePath.diplomaWorkspace(
                        familyId: familyId,
                        courseId: entry.courseId,
                        area: entry.familyEditor ? 'slutprov' : 'steg',
                      ),
                    );
                    if (context.mounted) ref.invalidate(provider);
                  },
                ),
            ],
          ),
        );
  }
}

class _Editor extends ConsumerWidget {
  const _Editor({
    required this.courseId,
    required this.area,
    this.reviewId,
    this.courseTitle,
  });
  final String? courseTitle;
  final String courseId;
  final StudioAssessmentArea area;
  final String? reviewId;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final payload = ref
        .watch(studioCourseAssessmentsProvider(courseId))
        .valueOrNull;
    final family = payload?.courseFamilyId;
    final overview = family == null
        ? null
        : ref.watch(studioDiplomaOverviewProvider(family)).valueOrNull;
    final entry = overview?.entries
        .where(
          (entry) =>
              entry.courseId == courseId &&
              entry.familyEditor == (area == StudioAssessmentArea.family),
        )
        .firstOrNull;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (family != null)
          TextButton.icon(
            onPressed: () =>
                context.go(RoutePath.diplomaWorkspace(familyId: family)),
            icon: const Icon(Icons.view_list_outlined),
            label: const Text('Utbildningens översikt'),
          ),
        StudioAssessmentWindow(
          key: ValueKey((courseId, area, reviewId)),
          courseId: courseId,
          courseTitle: area == StudioAssessmentArea.family
              ? overview?.title
              : (entry?.title ?? courseTitle),
          area: area,
          reviewAssessmentId: reviewId,
        ),
      ],
    );
  }
}

class _OverviewTile extends StatelessWidget {
  const _OverviewTile({
    required this.title,
    required this.icon,
    required this.onTap,
    this.details = const [],
  });
  final String title;
  final IconData icon;
  final VoidCallback onTap;
  final List<String> details;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(top: 12),
    child: GlassCard(
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: ListTile(
        leading: Icon(icon),
        title: Text(title),
        trailing: const Icon(Icons.chevron_right),
        subtitle: details.isEmpty ? null : Text(details.join('\n')),
        onTap: onTap,
      ),
    ),
  );
}
