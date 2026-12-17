import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:url_launcher/url_launcher_string.dart';

import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/core/release/learner_release_ui_policy.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/offers/navigation/special_offer_navigation.dart';
import 'package:aveli/features/teacher_identity/application/teacher_identity_providers.dart';
import 'package:aveli/features/teacher_identity/data/teacher_identity_repository.dart';
import 'package:aveli/shared/media/aveli_lesson_media_player.dart';
import 'package:aveli/shared/theme/design_tokens.dart';
import 'package:aveli/shared/theme/ui_consts.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/background_layer.dart';
import 'package:aveli/shared/widgets/glass_card.dart';
import 'package:aveli/shared/widgets/profile_window_sheet.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';

class TeacherProfilePage extends ConsumerWidget {
  const TeacherProfilePage({super.key, required this.userId});

  final String userId;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final asyncProfile = ref.watch(teacherIdentityProvider(userId));
    return asyncProfile.when(
      loading: () => const AppScaffold(
        title: 'Lärare',
        logoSize: 0,
        body: Center(child: CircularProgressIndicator()),
      ),
      error: (error, _) => AppScaffold(
        title: 'Lärare',
        logoSize: 0,
        body: Center(
          child: Padding(
            padding: const EdgeInsets.all(24),
            child: Text(_friendlyError(error), textAlign: TextAlign.center),
          ),
        ),
      ),
      data: (profile) => _TeacherIdentityContent(profile: profile),
    );
  }
}

class _TeacherIdentityContent extends ConsumerWidget {
  const _TeacherIdentityContent({required this.profile});

  final TeacherIdentityPublicProfile profile;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final teacher = profile.teacher;
    final releasePolicy = ref.watch(learnerReleaseUiPolicyProvider);
    final showSpecialOffers =
        profile.specialOffers.isNotEmpty &&
        !releasePolicy.hideSpecialOfferAcquisitionSurfaces;
    return AppScaffold(
      title: teacher.displayName,
      logoSize: 0,
      maxContentWidth: 1040,
      extendBodyBehindAppBar: true,
      transparentAppBar: true,
      background: const BackgroundLayer.lesson(),
      contentPadding: const EdgeInsets.fromLTRB(16, 96, 16, 32),
      body: ListView(
        children: [
          _TeacherHero(teacher: teacher),
          if (profile.blocks.isNotEmpty) ...[
            const SizedBox(height: 16),
            _TeacherBlocks(blocks: profile.blocks),
          ],
          if (profile.courses.isNotEmpty) ...[
            const SizedBox(height: 18),
            _TeacherCourses(courses: profile.courses),
          ],
          if (showSpecialOffers) ...[
            const SizedBox(height: 18),
            _TeacherOffers(offers: profile.specialOffers),
          ],
        ],
      ),
    );
  }
}

class _TeacherHero extends StatelessWidget {
  const _TeacherHero({required this.teacher});

  final TeacherIdentityTeacher teacher;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return GlassCard(
      padding: const EdgeInsets.all(22),
      opacity: 0.20,
      borderRadius: BorderRadius.circular(26),
      borderColor: Colors.white.withValues(alpha: 0.20),
      child: LayoutBuilder(
        builder: (context, constraints) {
          final compact = constraints.maxWidth < 620;
          final avatar = ProfileWindowTrigger(
            userId: teacher.teacherId,
            semanticLabel: teacher.displayName,
            child: _TeacherAvatar(url: teacher.profileImageUrl),
          );
          final text = Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                teacher.displayName,
                style: theme.textTheme.headlineMedium?.copyWith(
                  color: Colors.white,
                  fontWeight: FontWeight.w900,
                ),
              ),
              if (teacher.shortBio.trim().isNotEmpty) ...[
                const SizedBox(height: 10),
                Text(
                  teacher.shortBio,
                  style: theme.textTheme.bodyLarge?.copyWith(
                    color: DesignTokens.bodyTextColor,
                    height: 1.35,
                  ),
                ),
              ],
            ],
          );
          if (compact) {
            return Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [avatar, const SizedBox(height: 16), text],
            );
          }
          return Row(
            crossAxisAlignment: CrossAxisAlignment.center,
            children: [
              avatar,
              const SizedBox(width: 20),
              Expanded(child: text),
            ],
          );
        },
      ),
    );
  }
}

class _TeacherAvatar extends StatelessWidget {
  const _TeacherAvatar({required this.url});

  final String? url;

  @override
  Widget build(BuildContext context) {
    final hasUrl = url != null && url!.trim().isNotEmpty;
    return ClipOval(
      child: SizedBox.square(
        dimension: 118,
        child: hasUrl
            ? Image.network(
                url!,
                fit: BoxFit.cover,
                errorBuilder: (context, error, stackTrace) =>
                    _fallback(context),
              )
            : _fallback(context),
      ),
    );
  }

  Widget _fallback(BuildContext context) {
    return DecoratedBox(
      decoration: BoxDecoration(
        gradient: kBrandBluePurpleGradient,
        borderRadius: BorderRadius.circular(999),
      ),
      child: const Icon(Icons.person_rounded, color: Colors.white, size: 54),
    );
  }
}

class _TeacherBlocks extends StatelessWidget {
  const _TeacherBlocks({required this.blocks});

  final List<TeacherIdentityBlock> blocks;

  @override
  Widget build(BuildContext context) {
    return Column(
      children: [
        for (var index = 0; index < blocks.length; index += 1) ...[
          if (index > 0) const SizedBox(height: 12),
          _TeacherBlockCard(block: blocks[index]),
        ],
      ],
    );
  }
}

class _TeacherBlockCard extends StatelessWidget {
  const _TeacherBlockCard({required this.block});

  final TeacherIdentityBlock block;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return GlassCard(
      padding: const EdgeInsets.all(18),
      opacity: 0.18,
      borderRadius: BorderRadius.circular(22),
      borderColor: Colors.white.withValues(alpha: 0.16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (block.title != null) ...[
            Text(
              block.title!,
              style: theme.textTheme.titleLarge?.copyWith(
                color: Colors.white,
                fontWeight: FontWeight.w900,
              ),
            ),
            const SizedBox(height: 10),
          ],
          _TeacherBlockBody(block: block),
          if (block.caption != null) ...[
            const SizedBox(height: 10),
            Text(
              block.caption!,
              style: theme.textTheme.bodySmall?.copyWith(
                color: DesignTokens.bodyTextColor,
              ),
            ),
          ],
        ],
      ),
    );
  }
}

class _TeacherBlockBody extends StatelessWidget {
  const _TeacherBlockBody({required this.block});

  final TeacherIdentityBlock block;

  @override
  Widget build(BuildContext context) {
    final media = block.media;
    final title = block.title ?? 'Aveli';
    switch (block.type) {
      case 'text':
        return Text(
          block.body ?? '',
          style: Theme.of(context).textTheme.bodyLarge?.copyWith(
            color: DesignTokens.bodyTextColor,
            height: 1.42,
          ),
        );
      case 'image':
        if (media == null) return const SizedBox.shrink();
        return ClipRRect(
          borderRadius: BorderRadius.circular(14),
          child: Image.network(media.resolvedUrl, fit: BoxFit.cover),
        );
      case 'video':
      case 'audio':
        if (media == null) return const SizedBox.shrink();
        return AveliLessonMediaPlayer(
          mediaUrl: media.resolvedUrl,
          title: title,
          kind: block.type,
        );
      case 'pdf':
        if (media == null) return const SizedBox.shrink();
        return Align(
          alignment: Alignment.centerLeft,
          child: OutlinedButton.icon(
            onPressed: () => launchUrlString(media.resolvedUrl),
            icon: const Icon(Icons.picture_as_pdf_rounded),
            label: const Text('Öppna PDF'),
          ),
        );
      default:
        return const SizedBox.shrink();
    }
  }
}

class _TeacherCourses extends StatelessWidget {
  const _TeacherCourses({required this.courses});

  final List<TeacherIdentityCourse> courses;

  @override
  Widget build(BuildContext context) {
    return _TeacherSection(
      title: 'Kurser',
      children: courses
          .map((course) => _TeacherCourseCard(course: course))
          .toList(growable: false),
    );
  }
}

class _TeacherCourseCard extends StatelessWidget {
  const _TeacherCourseCard({required this.course});

  final TeacherIdentityCourse course;

  @override
  Widget build(BuildContext context) {
    return _LinkedTrustCard(
      imageUrl: course.coverUrl,
      title: course.title,
      subtitle: course.description,
      actionLabel: 'Visa kurs',
      onPressed: () => context.push(RoutePath.courseWithSlug(course.slug)),
    );
  }
}

class _TeacherOffers extends StatelessWidget {
  const _TeacherOffers({required this.offers});

  final List<TeacherIdentitySpecialOffer> offers;

  @override
  Widget build(BuildContext context) {
    return _TeacherSection(
      title: 'Specialerbjudanden',
      children: offers
          .map((offer) => _TeacherOfferCard(offer: offer))
          .toList(growable: false),
    );
  }
}

class _TeacherOfferCard extends StatelessWidget {
  const _TeacherOfferCard({required this.offer});

  final TeacherIdentitySpecialOffer offer;

  @override
  Widget build(BuildContext context) {
    final price = offer.formattedPrice?.trim();
    return _LinkedTrustCard(
      imageUrl: offer.imageUrl,
      title: offer.productTitle,
      subtitle: price == null || price.isEmpty
          ? offer.productTagline ?? offer.packageDescription
          : price,
      actionLabel: 'Visa erbjudande',
      onPressed: () =>
          openSpecialOfferFromCard(context, specialOfferId: offer.id),
    );
  }
}

class _TeacherSection extends StatelessWidget {
  const _TeacherSection({required this.title, required this.children});

  final String title;
  final List<Widget> children;

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          title,
          style: Theme.of(context).textTheme.titleLarge?.copyWith(
            color: Colors.white,
            fontWeight: FontWeight.w900,
          ),
        ),
        const SizedBox(height: 10),
        for (var index = 0; index < children.length; index += 1) ...[
          if (index > 0) const SizedBox(height: 10),
          children[index],
        ],
      ],
    );
  }
}

class _LinkedTrustCard extends StatelessWidget {
  const _LinkedTrustCard({
    required this.imageUrl,
    required this.title,
    required this.subtitle,
    required this.actionLabel,
    required this.onPressed,
  });

  final String? imageUrl;
  final String title;
  final String? subtitle;
  final String actionLabel;
  final VoidCallback onPressed;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final normalizedImage = imageUrl?.trim();
    return GlassCard(
      padding: const EdgeInsets.all(12),
      opacity: 0.16,
      borderRadius: BorderRadius.circular(18),
      borderColor: Colors.white.withValues(alpha: 0.14),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          ClipRRect(
            borderRadius: BorderRadius.circular(14),
            child: SizedBox.square(
              dimension: 72,
              child: normalizedImage == null || normalizedImage.isEmpty
                  ? const ColoredBox(
                      color: Color(0x3323C7DD),
                      child: Icon(Icons.auto_stories_rounded),
                    )
                  : Image.network(
                      normalizedImage,
                      fit: BoxFit.cover,
                      errorBuilder: (context, error, stackTrace) =>
                          const ColoredBox(
                            color: Color(0x3323C7DD),
                            child: Icon(Icons.auto_stories_rounded),
                          ),
                    ),
            ),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  title,
                  style: theme.textTheme.titleMedium?.copyWith(
                    color: Colors.white,
                    fontWeight: FontWeight.w900,
                  ),
                ),
                if (subtitle != null && subtitle!.trim().isNotEmpty) ...[
                  const SizedBox(height: 5),
                  Text(
                    subtitle!,
                    maxLines: 3,
                    overflow: TextOverflow.ellipsis,
                    style: theme.textTheme.bodyMedium?.copyWith(
                      color: DesignTokens.bodyTextColor,
                    ),
                  ),
                ],
                const SizedBox(height: 10),
                GradientButton(
                  onPressed: onPressed,
                  gradient: kBrandBluePurpleGradient,
                  borderRadius: BorderRadius.circular(12),
                  padding: const EdgeInsets.symmetric(
                    horizontal: 12,
                    vertical: 8,
                  ),
                  child: Text(
                    actionLabel,
                    style: const TextStyle(fontWeight: FontWeight.w800),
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

String _friendlyError(Object error) {
  if (error is AppFailure && error.kind == AppFailureKind.notFound) {
    return 'Läraren hittades inte.';
  }
  return 'Lärarprofilen kunde inte laddas just nu.';
}
