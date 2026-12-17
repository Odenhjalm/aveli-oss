import 'package:flutter/material.dart';

class ClassroomConversationMessageWindow extends StatelessWidget {
  const ClassroomConversationMessageWindow({
    super.key,
    required this.child,
    this.minimumMessageHeight = 80,
    this.spacing = 10,
  });

  final Widget child;
  final double minimumMessageHeight;
  final double spacing;

  static const visibleMessageCount = 4;

  @override
  Widget build(BuildContext context) {
    return ConstrainedBox(
      constraints: BoxConstraints(
        maxHeight:
            visibleMessageCount * minimumMessageHeight +
            (visibleMessageCount - 1) * spacing,
      ),
      child: SingleChildScrollView(primary: false, reverse: true, child: child),
    );
  }
}

class ClassroomConversationMessageList extends StatelessWidget {
  const ClassroomConversationMessageList({
    super.key,
    required this.children,
    this.minimumMessageHeight = 80,
    this.spacing = 10,
  });

  final List<Widget> children;
  final double minimumMessageHeight;
  final double spacing;

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        for (var index = 0; index < children.length; index++) ...[
          if (index > 0) SizedBox(height: spacing),
          ConstrainedBox(
            constraints: BoxConstraints(minHeight: minimumMessageHeight),
            child: children[index],
          ),
        ],
      ],
    );
  }
}
