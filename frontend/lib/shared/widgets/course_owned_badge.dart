import 'package:flutter/material.dart';

import 'package:aveli/shared/theme/ui_consts.dart';

class CourseOwnedBadge extends StatelessWidget {
  const CourseOwnedBadge({
    super.key,
    this.size = 22,
    this.semanticLabel = 'Du har tillgång till kursen',
  }) : assert(size > 0);

  final double size;
  final String semanticLabel;

  static const double cornerInset = 10;

  static const LinearGradient _fillGradient = LinearGradient(
    begin: Alignment.topLeft,
    end: Alignment.bottomRight,
    colors: [kBrandTurquoise, kBrandLilac, kBrandLilac],
    stops: [0.0, 0.55, 1.0],
  );

  @override
  Widget build(BuildContext context) {
    return Semantics(
      label: semanticLabel,
      child: Container(
        width: size,
        height: size,
        decoration: BoxDecoration(
          shape: BoxShape.circle,
          gradient: _fillGradient,
          border: Border.all(
            color: Colors.white.withValues(alpha: 0.9),
            width: 1.5,
          ),
          boxShadow: [
            BoxShadow(
              color: const Color(0xFF000000).withValues(alpha: 0.18),
              blurRadius: 8,
              offset: const Offset(0, 2),
            ),
          ],
        ),
        child: Icon(
          Icons.check_rounded,
          size: size * 0.62,
          color: Colors.white,
        ),
      ),
    );
  }
}

class CourseOwnedBadgeOverlay extends StatelessWidget {
  const CourseOwnedBadgeOverlay({
    super.key,
    required this.isOwned,
    required this.courseId,
    required this.child,
    this.badgeSize = 22,
  });

  final bool isOwned;
  final String courseId;
  final Widget child;
  final double badgeSize;

  static Key badgeKeyFor(String courseId) =>
      ValueKey<String>('course-owned-badge:$courseId');

  @override
  Widget build(BuildContext context) {
    if (!isOwned) {
      return child;
    }
    return Stack(
      children: [
        child,
        Positioned(
          top: CourseOwnedBadge.cornerInset,
          right: CourseOwnedBadge.cornerInset,
          child: IgnorePointer(
            child: CourseOwnedBadge(
              key: badgeKeyFor(courseId),
              size: badgeSize,
            ),
          ),
        ),
      ],
    );
  }
}
