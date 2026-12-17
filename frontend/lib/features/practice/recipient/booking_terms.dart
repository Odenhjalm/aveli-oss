import 'dart:convert';
import 'dart:typed_data';

import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

import 'recipient_models.dart';

class BookingTermsReview extends StatefulWidget {
  const BookingTermsReview({
    super.key,
    required this.terms,
    required this.onBook,
    required this.onBack,
  });
  final BookingTermsOffer terms;
  final VoidCallback onBook, onBack;
  @override
  State<BookingTermsReview> createState() => _BookingTermsReviewState();
}

class _BookingTermsReviewState extends State<BookingTermsReview> {
  bool accepted = false, attempted = false;
  @override
  Widget build(BuildContext context) {
    final terms = widget.terms, labels = terms.labels;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(labels['offer']!, style: Theme.of(context).textTheme.titleMedium),
        Text(labels['counterparty']!),
        _DocumentCopy(
          document: terms,
          labels: labels,
          fileName: 'Aveli-DPP.txt',
        ),
        CheckboxListTile(
          contentPadding: EdgeInsets.zero,
          controlAffinity: ListTileControlAffinity.leading,
          value: accepted,
          title: Text(labels['accept']!),
          onChanged: (value) => setState(() => accepted = value == true),
        ),
        if (attempted && !accepted)
          Semantics(liveRegion: true, child: Text(labels['required']!)),
        Wrap(
          spacing: 12,
          children: [
            FilledButton(
              onPressed: () {
                if (accepted) {
                  widget.onBook();
                } else {
                  setState(() => attempted = true);
                }
              },
              child: Text(labels['book']!),
            ),
            TextButton(onPressed: widget.onBack, child: Text(labels['back']!)),
          ],
        ),
      ],
    );
  }
}

class BookingTermsReceiptView extends StatelessWidget {
  const BookingTermsReceiptView({
    super.key,
    required this.receipt,
    required this.bookingRef,
  });
  final BookingTermsReceipt receipt;
  final String bookingRef;
  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Text(receipt.labels['accepted']!),
      _DocumentCopy(
        document: receipt,
        copy: receipt.copy,
        labels: receipt.labels,
        fileName: 'Aveli-DPP-$bookingRef.txt',
      ),
    ],
  );
}

class _DocumentCopy extends StatefulWidget {
  const _DocumentCopy({
    required this.document,
    this.copy,
    required this.labels,
    required this.fileName,
  });
  final BookingTermsDocument document;
  final String? copy;
  final Map<String, String> labels;
  final String fileName;
  @override
  State<_DocumentCopy> createState() => _DocumentCopyState();
}

class _DocumentCopyState extends State<_DocumentCopy> {
  bool open = false, saveFailed = false;

  Future<void> _save() async {
    setState(() => saveFailed = false);
    try {
      await FilePicker.platform.saveFile(
        fileName: widget.fileName,
        bytes: Uint8List.fromList(
          utf8.encode(widget.copy ?? widget.document.text),
        ),
      );
    } on Object {
      if (mounted) setState(() => saveFailed = true);
    }
  }

  @override
  Widget build(BuildContext context) {
    final document = widget.document, copy = widget.copy;
    final receiptHeader = copy
        ?.substring(0, copy.length - document.text.length)
        .trimRight();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Wrap(
          spacing: 8,
          children: [
            TextButton(
              onPressed: () => setState(() => open = !open),
              child: Text(widget.labels['read']!),
            ),
            TextButton(onPressed: _save, child: Text(widget.labels['save']!)),
          ],
        ),
        if (saveFailed)
          Semantics(
            liveRegion: true,
            child: Text(widget.labels['save_error']!),
          ),
        if (open) ...[
          if (receiptHeader != null) SelectableText(receiptHeader),
          _TermsText(document.text),
        ],
      ],
    );
  }
}

class _TermsText extends StatelessWidget {
  const _TermsText(this.text);
  final String text;
  static final link = RegExp(r'\[([^\]]+)\]\((https://[^\s)]+)\)');
  @override
  Widget build(BuildContext context) {
    final blocks = <Widget>[];
    for (final block in text.trimRight().split('\n\n')) {
      final style = Theme.of(context).textTheme;
      if (block.startsWith('# ') || block.startsWith('## ')) {
        blocks.add(
          Text(
            block.substring(block.indexOf(' ') + 1),
            style: block.startsWith('# ')
                ? style.titleLarge
                : style.titleMedium,
          ),
        );
        continue;
      }
      if (block.startsWith('**') && block.endsWith('**') && block.length > 4) {
        blocks.add(
          Text(block.substring(2, block.length - 2), style: style.labelLarge),
        );
        continue;
      }
      final links = link.allMatches(block);
      blocks.add(Text(block.replaceAllMapped(link, (m) => m[1]!)));
      for (final match in links) {
        final url = Uri.parse(match[2]!);
        blocks.add(
          TextButton(
            onPressed: () async {
              try {
                await launchUrl(url);
              } on Exception {
                /* The URL remains selectable on the page. */
              }
            },
            child: Text(url.toString()),
          ),
        );
      }
    }
    return SelectionArea(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          for (final block in blocks)
            Padding(padding: const EdgeInsets.only(bottom: 12), child: block),
        ],
      ),
    );
  }
}
