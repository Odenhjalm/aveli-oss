import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/features/classrooms/application/live_conversation_socket_controller.dart';
import 'package:aveli/features/classrooms/data/classroom_entry_view_repository.dart';
import 'package:aveli/features/classrooms/data/gathering_conversation_moderation_repository.dart';
import 'package:aveli/features/classrooms/data/live_conversation_delivered_message.dart';
import 'package:aveli/shared/widgets/app_avatar.dart';
import 'package:aveli/shared/widgets/profile_window_sheet.dart';

const int _liveRegisterVisibleMessageCount = 4;

const double _liveRegisterOneLineMessageHeight = 40;
const double _liveRegisterMessageSpacing = 12;
const double _liveRegisterWindowHeight =
    (_liveRegisterVisibleMessageCount * _liveRegisterOneLineMessageHeight) +
    ((_liveRegisterVisibleMessageCount - 1) * _liveRegisterMessageSpacing);

class LiveConversationRegister extends ConsumerStatefulWidget {
  const LiveConversationRegister({
    super.key,
    required this.classroomId,
    required this.authoring,
    required this.moderation,
    this.gatheringId,
  });

  final String classroomId;

  final ClassroomLiveConversationAuthoring authoring;

  final ClassroomLiveConversationModeration moderation;

  final String? gatheringId;

  bool get offersModeration => moderation.isAvailable && gatheringId != null;

  @override
  ConsumerState<LiveConversationRegister> createState() =>
      _LiveConversationRegisterState();
}

class _LiveConversationRegisterState
    extends ConsumerState<LiveConversationRegister> {
  static const _newestEdgeTolerance = 24.0;

  final ScrollController _scrollController = ScrollController();
  final TextEditingController _composerController = TextEditingController();
  int _renderedCount = 0;
  int _highestRenderedSequence = 0;
  int _newTailMessageCount = 0;
  bool _followNewest = true;
  bool _newestScrollScheduled = false;
  bool _submitting = false;

  String? _moderatingMessageId;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      ref
          .read(
            liveConversationSocketControllerProvider(
              widget.classroomId,
            ).notifier,
          )
          .open();
    });
  }

  @override
  void dispose() {
    _scrollController.dispose();
    _composerController.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    if (_submitting) return;
    final body = _composerController.text.trim();
    if (body.isEmpty) return;

    setState(() => _submitting = true);
    final submission = await ref
        .read(
          liveConversationSocketControllerProvider(widget.classroomId).notifier,
        )
        .submitMessageIntent(body);
    if (!mounted) return;
    setState(() {
      _submitting = false;
      if (submission == LiveConversationIntentSubmission.submitted) {
        _composerController.clear();
      }
    });
  }

  Future<void> _moderate(
    LiveConversationDeliveredMessage message,
    LiveRegisterModerationAction action,
  ) async {
    final gatheringId = widget.gatheringId;
    if (!widget.offersModeration || gatheringId == null) return;
    if (_moderatingMessageId != null) return;

    setState(() => _moderatingMessageId = message.messageId);
    try {
      final repository = ref.read(
        gatheringConversationModerationRepositoryProvider,
      );
      final moderated = switch (action) {
        LiveRegisterModerationAction.hide => await repository.hideMessage(
          gatheringId: gatheringId,
          messageId: message.messageId,
        ),
        LiveRegisterModerationAction.restore => await repository.restoreMessage(
          gatheringId: gatheringId,
          messageId: message.messageId,
        ),
        LiveRegisterModerationAction.redact => await repository.redactMessage(
          gatheringId: gatheringId,
          messageId: message.messageId,
        ),
        LiveRegisterModerationAction.delete => await repository.deleteMessage(
          gatheringId: gatheringId,
          messageId: message.messageId,
        ),
      };
      if (!mounted) return;
      ref
          .read(
            liveConversationSocketControllerProvider(
              widget.classroomId,
            ).notifier,
          )
          .mergeProjectedMessage(moderated);
    } catch (_) {
    } finally {
      if (mounted) setState(() => _moderatingMessageId = null);
    }
  }

  void _syncNewestVisibility(List<LiveConversationDeliveredMessage> messages) {
    final deliveredCount = messages.length;
    if (deliveredCount == _renderedCount) return;

    var newTailCount = 0;
    for (final message in messages) {
      if (message.messageSequence > _highestRenderedSequence) {
        newTailCount += 1;
      }
    }
    if (newTailCount > 0) {
      _highestRenderedSequence = messages.last.messageSequence;
      if (!_followNewest) {
        _newTailMessageCount += newTailCount;
      }
    }
    _renderedCount = deliveredCount;
    if (_followNewest) {
      _scheduleNewestVisible();
    }
  }

  void _scheduleNewestVisible() {
    if (_newestScrollScheduled) return;
    _newestScrollScheduled = true;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _newestScrollScheduled = false;
      if (!mounted || !_followNewest || !_scrollController.hasClients) return;
      _scrollController.jumpTo(_scrollController.position.maxScrollExtent);
    });
  }

  bool _handleRegisterScroll(UserScrollNotification notification) {
    final followsNewest =
        notification.metrics.extentAfter <= _newestEdgeTolerance;
    if (followsNewest == _followNewest &&
        (!followsNewest || _newTailMessageCount == 0)) {
      return false;
    }
    setState(() {
      _followNewest = followsNewest;
      if (followsNewest) {
        _newTailMessageCount = 0;
      }
    });
    return false;
  }

  void _resumeFollowing() {
    setState(() {
      _followNewest = true;
      _newTailMessageCount = 0;
    });
    _scheduleNewestVisible();
  }

  String get _newTailMessageLabel => _newTailMessageCount == 1
      ? '1 nytt meddelande'
      : '$_newTailMessageCount nya meddelanden';

  @override
  Widget build(BuildContext context) {
    final socketState = ref.watch(
      liveConversationSocketControllerProvider(widget.classroomId),
    );
    final messages = socketState.deliveredMessages;
    _syncNewestVisibility(messages);

    final register = ConstrainedBox(
      constraints: const BoxConstraints(maxHeight: _liveRegisterWindowHeight),
      child: NotificationListener<UserScrollNotification>(
        onNotification: _handleRegisterScroll,
        child: ListView.builder(
          key: const ValueKey<String>('live-conversation-register-list'),
          controller: _scrollController,
          shrinkWrap: true,
          padding: EdgeInsets.zero,
          itemCount: messages.length,
          itemBuilder: (context, index) => Padding(
            padding: EdgeInsets.only(
              bottom: index == messages.length - 1
                  ? 0
                  : _liveRegisterMessageSpacing,
            ),
            child: _LiveRegisterMessage(
              message: messages[index],
              onModerate: widget.offersModeration ? _moderate : null,
              moderating:
                  _moderatingMessageId != null &&
                  _moderatingMessageId == messages[index].messageId,
            ),
          ),
        ),
      ),
    );

    return Semantics(
      key: const ValueKey<String>('live-conversation-register'),
      container: true,
      liveRegion: true,
      label: 'Samtalet i rummet just nu',
      child: LayoutBuilder(
        builder: (context, constraints) {
          return Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (messages.isEmpty)
                const _LiveRegisterEmptyState()
              else if (constraints.hasBoundedHeight)
                Flexible(child: register)
              else
                register,
              if (_newTailMessageCount > 0) ...[
                const SizedBox(height: 8),
                Align(
                  alignment: Alignment.centerRight,
                  child: Semantics(
                    key: const ValueKey<String>(
                      'live-conversation-new-message-indicator',
                    ),
                    container: true,
                    button: true,
                    label: '$_newTailMessageLabel. Gå till senaste.',
                    onTap: _resumeFollowing,
                    excludeSemantics: true,
                    child: TextButton.icon(
                      onPressed: _resumeFollowing,
                      icon: const Icon(Icons.arrow_downward_rounded, size: 18),
                      label: Text(_newTailMessageLabel),
                    ),
                  ),
                ),
              ],
              const SizedBox(height: 14),
              if (widget.authoring.isAvailable)
                _LiveRegisterComposer(
                  controller: _composerController,
                  submitting: _submitting,
                  onSubmit: _submit,
                )
              else
                _LiveRegisterReadOnlyNotice(message: widget.authoring.message),
            ],
          );
        },
      ),
    );
  }
}

class _LiveRegisterComposer extends StatelessWidget {
  const _LiveRegisterComposer({
    required this.controller,
    required this.submitting,
    required this.onSubmit,
  });

  final TextEditingController controller;
  final bool submitting;
  final VoidCallback onSubmit;

  @override
  Widget build(BuildContext context) {
    return Column(
      key: const ValueKey<String>('live-conversation-composer'),
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Semantics(
          label: 'Skriv i samtalet',
          textField: true,
          child: TextField(
            key: const ValueKey<String>('live-conversation-composer-input'),
            controller: controller,
            minLines: 1,
            maxLines: 4,
            maxLength: 4000,
            textInputAction: TextInputAction.newline,
            decoration: const InputDecoration(
              hintText: 'Skriv något till samtalet...',
              counterText: '',
              border: OutlineInputBorder(),
              isDense: true,
            ),
          ),
        ),
        const SizedBox(height: 8),
        Align(
          alignment: Alignment.centerRight,
          child: TextButton.icon(
            key: const ValueKey<String>('live-conversation-composer-send'),
            onPressed: submitting ? null : onSubmit,
            icon: submitting
                ? const SizedBox(
                    width: 16,
                    height: 16,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                : const Icon(Icons.send_outlined, size: 18),
            label: Text(submitting ? 'Skickar...' : 'Skicka'),
          ),
        ),
      ],
    );
  }
}

class _LiveRegisterReadOnlyNotice extends StatelessWidget {
  const _LiveRegisterReadOnlyNotice({required this.message});

  final String? message;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final text = message?.trim();
    if (text == null || text.isEmpty) return const SizedBox.shrink();
    return Row(
      key: const ValueKey<String>('live-conversation-read-only-notice'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Icon(
          Icons.visibility_outlined,
          size: 18,
          color: theme.colorScheme.onSurface.withValues(alpha: 0.6),
        ),
        const SizedBox(width: 9),
        Expanded(
          child: Text(
            text,
            style: theme.textTheme.bodySmall?.copyWith(
              color: theme.colorScheme.onSurface.withValues(alpha: 0.78),
            ),
          ),
        ),
      ],
    );
  }
}

enum LiveRegisterModerationAction { hide, restore, redact, delete }

typedef LiveRegisterModerationCallback =
    Future<void> Function(
      LiveConversationDeliveredMessage message,
      LiveRegisterModerationAction action,
    );

List<LiveRegisterModerationAction> liveRegisterModerationActionsFor(
  String visibilityState,
) {
  return switch (visibilityState) {
    'accepted' => const [
      LiveRegisterModerationAction.hide,
      LiveRegisterModerationAction.redact,
      LiveRegisterModerationAction.delete,
    ],
    'restored' => const [LiveRegisterModerationAction.hide],
    'hidden' => const [
      LiveRegisterModerationAction.restore,
      LiveRegisterModerationAction.redact,
      LiveRegisterModerationAction.delete,
    ],
    _ => const <LiveRegisterModerationAction>[],
  };
}

String liveRegisterModerationActionLabel(LiveRegisterModerationAction action) {
  return switch (action) {
    LiveRegisterModerationAction.hide => 'Göm',
    LiveRegisterModerationAction.restore => 'Visa igen',
    LiveRegisterModerationAction.redact => 'Dölj innehållet',
    LiveRegisterModerationAction.delete => 'Ta bort',
  };
}

const liveRegisterHiddenMarkerLabel = 'Gömd för deltagarna';

class _LiveRegisterMessage extends StatelessWidget {
  const _LiveRegisterMessage({
    required this.message,
    this.onModerate,
    this.moderating = false,
  });

  final LiveConversationDeliveredMessage message;

  final LiveRegisterModerationCallback? onModerate;

  final bool moderating;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final body = liveRegisterMessageBody(message);
    final removed = message.messageBody == null;
    final moderate = onModerate;
    final actions = moderate == null
        ? const <LiveRegisterModerationAction>[]
        : liveRegisterModerationActionsFor(message.visibilityState);
    final showHiddenMarker =
        moderate != null && message.visibilityState == 'hidden';
    return Padding(
      key: ValueKey<String>('live-register-message-${message.messageId}'),
      padding: const EdgeInsets.symmetric(vertical: 1),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          ProfileWindowTrigger.maybe(
            userId: message.authorState == 'active'
                ? message.authorSubjectId
                : null,
            semanticLabel: message.authorDisplayName,
            child: AppAvatar(
              key: ValueKey<String>(
                'live-register-avatar-${message.messageId}',
              ),
              url: message.authorAvatarUrl,
              size: 30,
            ),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  message.authorDisplayName,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: theme.textTheme.labelMedium?.copyWith(
                    fontWeight: FontWeight.w800,
                    color: theme.colorScheme.onSurface.withValues(alpha: 0.78),
                  ),
                ),
                const SizedBox(height: 3),
                Text(
                  body,
                  style: theme.textTheme.bodyMedium?.copyWith(
                    height: 1.36,
                    color: removed
                        ? theme.colorScheme.onSurface.withValues(alpha: 0.66)
                        : null,
                    fontStyle: removed ? FontStyle.italic : null,
                  ),
                ),
                if (showHiddenMarker)
                  Padding(
                    key: ValueKey<String>(
                      'live-register-hidden-marker-${message.messageId}',
                    ),
                    padding: const EdgeInsets.only(top: 4),
                    child: Text(
                      liveRegisterHiddenMarkerLabel,
                      style: theme.textTheme.labelSmall?.copyWith(
                        color: theme.colorScheme.onSurface.withValues(
                          alpha: 0.62,
                        ),
                      ),
                    ),
                  ),
              ],
            ),
          ),
          if (moderate != null && actions.isNotEmpty)
            _LiveRegisterModerationMenu(
              key: ValueKey<String>(
                'live-register-moderation-${message.messageId}',
              ),
              actions: actions,
              busy: moderating,
              onSelected: (action) => moderate(message, action),
            ),
        ],
      ),
    );
  }
}

class _LiveRegisterModerationMenu extends StatelessWidget {
  const _LiveRegisterModerationMenu({
    super.key,
    required this.actions,
    required this.busy,
    required this.onSelected,
  });

  final List<LiveRegisterModerationAction> actions;
  final bool busy;
  final void Function(LiveRegisterModerationAction action) onSelected;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    if (busy) {
      return const Padding(
        padding: EdgeInsets.only(left: 6, top: 4),
        child: SizedBox(
          width: 16,
          height: 16,
          child: CircularProgressIndicator(strokeWidth: 2),
        ),
      );
    }
    return PopupMenuButton<LiveRegisterModerationAction>(
      tooltip: 'Hantera reflektionen',
      icon: Icon(
        Icons.more_horiz,
        size: 18,
        color: theme.colorScheme.onSurface.withValues(alpha: 0.6),
      ),
      padding: EdgeInsets.zero,
      onSelected: onSelected,
      itemBuilder: (context) => [
        for (final action in actions)
          PopupMenuItem<LiveRegisterModerationAction>(
            key: ValueKey<String>(
              'live-register-moderation-action-${action.name}',
            ),
            value: action,
            child: Text(liveRegisterModerationActionLabel(action)),
          ),
      ],
    );
  }
}

class _LiveRegisterEmptyState extends StatelessWidget {
  const _LiveRegisterEmptyState();

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Icon(Icons.forum_outlined, color: theme.colorScheme.tertiary),
        const SizedBox(width: 11),
        const Expanded(
          child: Text(
            'Samtalet är stilla just nu. När någon delar en reflektion '
            'visas den här.',
          ),
        ),
      ],
    );
  }
}

String liveRegisterMessageBody(LiveConversationDeliveredMessage message) {
  final body = message.messageBody?.trim();
  if (body != null && body.isNotEmpty) return body;
  if (message.visibilityState == 'deleted') {
    return 'En reflektion har tagits bort.';
  }
  return 'En reflektion visas inte längre.';
}
