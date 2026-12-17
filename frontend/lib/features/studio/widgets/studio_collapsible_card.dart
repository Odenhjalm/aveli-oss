import 'package:flutter/material.dart';

import 'package:aveli/shared/widgets/glass_card.dart';

class StudioCollapsibleCard extends StatefulWidget {
  const StudioCollapsibleCard({
    super.key,
    required this.title,
    required this.child,
    this.subtitle,
    this.statusText,
    this.collapsedByDefault = false,
    this.toggleButtonKey,
    this.padding = const EdgeInsets.all(24),
    this.opacity = 0.16,
    this.borderColor,
  });

  final String title;
  final String? subtitle;
  final String? statusText;
  final bool collapsedByDefault;
  final Key? toggleButtonKey;
  final EdgeInsetsGeometry padding;
  final double opacity;
  final Color? borderColor;
  final Widget child;

  @override
  State<StudioCollapsibleCard> createState() => _StudioCollapsibleCardState();
}

class _StudioCollapsibleCardState extends State<StudioCollapsibleCard> {
  late bool _expanded = !widget.collapsedByDefault;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final statusText = widget.statusText?.trim();
    return GlassCard(
      padding: widget.padding,
      opacity: widget.opacity,
      borderColor: widget.borderColor,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          LayoutBuilder(
            builder: (context, constraints) {
              final heading = Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    widget.title,
                    style: theme.textTheme.titleLarge?.copyWith(
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  if (widget.subtitle != null) ...[
                    const SizedBox(height: 12),
                    Text(widget.subtitle!, style: theme.textTheme.bodyMedium),
                  ],
                  if (statusText != null && statusText.isNotEmpty) ...[
                    const SizedBox(height: 12),
                    DecoratedBox(
                      decoration: BoxDecoration(
                        color: Colors.white.withValues(alpha: 0.12),
                        borderRadius: BorderRadius.circular(999),
                        border: Border.all(
                          color: Colors.white.withValues(alpha: 0.16),
                        ),
                      ),
                      child: Padding(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 12,
                          vertical: 6,
                        ),
                        child: Text(
                          statusText,
                          style: theme.textTheme.bodySmall?.copyWith(
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                      ),
                    ),
                  ],
                ],
              );
              final toggle = TextButton.icon(
                key: widget.toggleButtonKey,
                onPressed: () => setState(() => _expanded = !_expanded),
                icon: Icon(
                  _expanded
                      ? Icons.keyboard_arrow_up_outlined
                      : Icons.keyboard_arrow_down_outlined,
                ),
                label: Text(_expanded ? 'Dölj' : 'Visa'),
              );

              if (constraints.maxWidth < 420) {
                return Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    heading,
                    const SizedBox(height: 12),
                    Align(alignment: Alignment.centerLeft, child: toggle),
                  ],
                );
              }

              return Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Expanded(child: heading),
                  const SizedBox(width: 12),
                  toggle,
                ],
              );
            },
          ),
          Offstage(
            offstage: !_expanded,
            child: TickerMode(
              enabled: _expanded,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [const SizedBox(height: 16), widget.child],
              ),
            ),
          ),
        ],
      ),
    );
  }
}
