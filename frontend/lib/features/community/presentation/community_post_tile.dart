import 'package:flutter/material.dart';

import 'package:aveli/data/models/community_post.dart';
import 'package:aveli/shared/widgets/app_avatar.dart';
import 'package:aveli/shared/widgets/profile_window_sheet.dart';

class CommunityPostTile extends StatelessWidget {
  const CommunityPostTile({super.key, required this.post});

  final CommunityPost post;

  static String? _runtimeText(Object? value) {
    if (value is! String) return null;
    final text = value.trim();
    return text.isEmpty ? null : text;
  }

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final displayName = _runtimeText(post.profile?.displayName);
    return Padding(
      key: ValueKey<String>('feed-post-${post.id}'),
      padding: const EdgeInsets.symmetric(vertical: 8),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          Row(
            children: [
              ProfileWindowTrigger(
                userId: post.authorId,
                semanticLabel: displayName,
                child: AppAvatar(
                  key: ValueKey<String>('feed-post-avatar-${post.id}'),
                  url: post.profile?.photoUrl,
                  size: 28,
                ),
              ),
              if (displayName != null) ...[
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    displayName,
                    style: t.titleSmall?.copyWith(fontWeight: FontWeight.w700),
                  ),
                ),
              ],
            ],
          ),
          const SizedBox(height: 4),
          Text(post.content, style: t.bodyMedium),
        ],
      ),
    );
  }
}
