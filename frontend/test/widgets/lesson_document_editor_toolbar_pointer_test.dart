import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/editor/document/lesson_document.dart';
import 'package:aveli/editor/document/lesson_document_editor.dart';

void main() {
  testWidgets(
    'heading applies after typing and selecting all with the keyboard',
    (tester) async {
      final controller = LessonDocumentEditorController();
      final results = <LessonEditorCommandResult>[];
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: SizedBox(
              height: 520,
              child: LessonDocumentEditor(
                document: const LessonDocument(
                  blocks: [
                    LessonParagraphBlock(children: [LessonTextRun('Original')]),
                  ],
                ),
                controller: controller,
                onCommandResult: results.add,
              ),
            ),
          ),
        ),
      );
      final fieldFinder = find.byKey(
        const ValueKey('lesson_document_editor_node_0'),
      );
      await tester.tap(fieldFinder, kind: PointerDeviceKind.mouse);
      await tester.pump();
      await tester.enterText(fieldFinder, 'New heading');
      await tester.pump();
      await tester.sendKeyDownEvent(LogicalKeyboardKey.metaLeft);
      await tester.sendKeyEvent(LogicalKeyboardKey.keyA);
      await tester.sendKeyUpEvent(LogicalKeyboardKey.metaLeft);
      await tester.pump();
      final field = tester.widget<TextField>(fieldFinder);
      expect(
        field.controller!.selection,
        const TextSelection(baseOffset: 0, extentOffset: 11),
      );

      final button = find.byKey(const Key('lesson_document_toolbar_heading'));
      await tester.ensureVisible(button);
      final mouse = await tester.startGesture(
        tester.getCenter(button),
        kind: PointerDeviceKind.mouse,
      );
      await tester.pump(const Duration(milliseconds: 50));
      await mouse.up();
      await tester.pump();

      expect(results, hasLength(1));
      expect(results.single.failure, isNull);
      expect(
        controller.currentDocument!.blocks.single,
        isA<LessonHeadingBlock>(),
      );
    },
    variant: TargetPlatformVariant.only(TargetPlatform.macOS),
  );

  for (final selection in <TextSelection>[
    const TextSelection(baseOffset: 0, extentOffset: 16),
    const TextSelection(baseOffset: 6, extentOffset: 10),
  ]) {
    testWidgets(
      'heading applies on the first mouse click with selection $selection',
      (tester) async {
        final controller = LessonDocumentEditorController();
        final results = <LessonEditorCommandResult>[];
        await tester.pumpWidget(
          MaterialApp(
            theme: ThemeData(platform: TargetPlatform.macOS),
            home: Scaffold(
              body: SizedBox(
                height: 520,
                child: LessonDocumentEditor(
                  document: const LessonDocument(
                    blocks: [
                      LessonParagraphBlock(
                        children: [LessonTextRun('Alpha Beta Gamma')],
                      ),
                    ],
                  ),
                  controller: controller,
                  onCommandResult: results.add,
                ),
              ),
            ),
          ),
        );
        final fieldFinder = find.byKey(
          const ValueKey('lesson_document_editor_node_0'),
        );
        await tester.tap(fieldFinder, kind: PointerDeviceKind.mouse);
        await tester.pump();
        tester.testTextInput.updateEditingValue(
          TextEditingValue(text: 'Alpha Beta Gamma', selection: selection),
        );
        await tester.pump();

        final button = find.byKey(const Key('lesson_document_toolbar_heading'));
        await tester.ensureVisible(button);
        final mouse = await tester.startGesture(
          tester.getCenter(button),
          kind: PointerDeviceKind.mouse,
        );
        await tester.pump(const Duration(milliseconds: 50));
        expect(
          tester.widget<TextField>(fieldFinder).focusNode!.hasFocus,
          isTrue,
          reason:
              'Pressing a formatting button must keep the text field focused',
        );
        await mouse.up();
        await tester.pump();

        expect(results, hasLength(1));
        expect(results.single.failure, isNull);
        expect(
          controller.currentDocument!.blocks
              .whereType<LessonHeadingBlock>()
              .single
              .children
              .map((run) => run.text)
              .join(),
          'Alpha Beta Gamma'.substring(selection.start, selection.end),
        );
      },
    );
  }

  testWidgets(
    'heading applies after typing and selecting a range with a mouse drag',
    (tester) async {
      final controller = await _pumpEditor(tester, 'Original');
      final fieldFinder = find.byKey(
        const ValueKey('lesson_document_editor_node_0'),
      );
      await tester.tap(fieldFinder, kind: PointerDeviceKind.mouse);
      await tester.pump();
      await tester.enterText(fieldFinder, 'Alpha Beta Gamma');
      await tester.pump();
      final editable = tester.state<EditableTextState>(
        find.descendant(of: fieldFinder, matching: find.byType(EditableText)),
      );
      final renderEditable = editable.renderEditable;
      Offset caretCenter(int offset) => renderEditable.localToGlobal(
        renderEditable
            .getLocalRectForCaret(TextPosition(offset: offset))
            .center,
      );
      final mouse = await tester.startGesture(
        caretCenter(6),
        kind: PointerDeviceKind.mouse,
      );
      await tester.pump(const Duration(milliseconds: 50));
      await mouse.moveTo(caretCenter(10));
      await tester.pump(const Duration(milliseconds: 50));
      await mouse.up();
      await tester.pump();
      expect(
        tester.widget<TextField>(fieldFinder).controller!.selection,
        const TextSelection(baseOffset: 6, extentOffset: 10),
      );

      await _clickToolbar(tester, 'heading');

      expect(controller.lastCommandResult?.failure, isNull);
      expect(controller.currentDocument!.blocks.map((block) => block.type), [
        'paragraph',
        'heading',
        'paragraph',
      ]);
      expect(
        (controller.currentDocument!.blocks[1] as LessonHeadingBlock)
            .children
            .single
            .text,
        'Beta',
      );
    },
    variant: TargetPlatformVariant.only(TargetPlatform.macOS),
  );

  testWidgets('heading applies immediately after bold on the same selection', (
    tester,
  ) async {
    final controller = await _pumpEditor(tester, 'Alpha Beta Gamma');
    final fieldFinder = find.byKey(
      const ValueKey('lesson_document_editor_node_0'),
    );
    await tester.tap(fieldFinder, kind: PointerDeviceKind.mouse);
    await tester.pump();
    tester.testTextInput.updateEditingValue(
      const TextEditingValue(
        text: 'Alpha Beta Gamma',
        selection: TextSelection(baseOffset: 6, extentOffset: 10),
      ),
    );
    await tester.pump();

    await _clickToolbar(tester, 'bold');
    final boldBlock =
        controller.currentDocument!.blocks.single as LessonParagraphBlock;
    expect(boldBlock.children[1].marks, contains(LessonInlineMark.bold));
    await _clickToolbar(tester, 'heading');

    expect(controller.lastCommandResult?.failure, isNull);
    final heading = controller.currentDocument!.blocks[1] as LessonHeadingBlock;
    expect(heading.children.single.text, 'Beta');
    expect(heading.children.single.marks, contains(LessonInlineMark.bold));
  });

  testWidgets(
    'a fresh keyboard selection uses the current document revision',
    (tester) async {
      final controller = await _pumpEditor(
        tester,
        'Alpha Beta Gamma',
        withMedia: true,
      );
      final fieldFinder = find.byKey(
        const ValueKey('lesson_document_editor_node_0'),
      );
      await tester.tap(fieldFinder, kind: PointerDeviceKind.mouse);
      await tester.pump();
      tester.testTextInput.updateEditingValue(
        const TextEditingValue(
          text: 'Alpha Beta Gamma',
          selection: TextSelection(baseOffset: 6, extentOffset: 10),
        ),
      );
      await tester.pump();
      expect(
        controller.replaceMediaReference(
          fromLessonMediaId: '11111111-1111-4111-8111-111111111111',
          toLessonMediaId: '22222222-2222-4222-8222-222222222222',
          mediaType: 'image',
        ),
        isTrue,
      );
      await tester.pump();

      await tester.sendKeyDownEvent(LogicalKeyboardKey.metaLeft);
      await tester.sendKeyEvent(LogicalKeyboardKey.keyA);
      await tester.sendKeyUpEvent(LogicalKeyboardKey.metaLeft);
      await tester.pump();
      await _clickToolbar(tester, 'heading');

      expect(controller.lastCommandResult?.applied, isTrue);
      expect(controller.currentDocument!.blocks.map((block) => block.type), [
        'heading',
        'media',
      ]);
      expect(
        (controller.currentDocument!.blocks.last as LessonMediaBlock)
            .lessonMediaId,
        '22222222-2222-4222-8222-222222222222',
      );
    },
    variant: TargetPlatformVariant.only(TargetPlatform.macOS),
  );

  testWidgets('clicking outside the editor still releases text field focus', (
    tester,
  ) async {
    await _pumpEditor(tester, 'Alpha Beta Gamma');
    final fieldFinder = find.byKey(
      const ValueKey('lesson_document_editor_node_0'),
    );
    await tester.tap(fieldFinder, kind: PointerDeviceKind.mouse);
    await tester.pump();
    final focusNode = tester.widget<TextField>(fieldFinder).focusNode!;
    expect(focusNode.hasFocus, isTrue);

    await tester.tapAt(const Offset(400, 580), kind: PointerDeviceKind.mouse);
    await tester.pump();

    expect(focusNode.hasFocus, isFalse);
  });
}

Future<LessonDocumentEditorController> _pumpEditor(
  WidgetTester tester,
  String text, {
  bool withMedia = false,
}) async {
  final controller = LessonDocumentEditorController();
  await tester.pumpWidget(
    MaterialApp(
      theme: ThemeData(platform: TargetPlatform.macOS),
      home: Scaffold(
        body: SizedBox(
          height: 520,
          child: LessonDocumentEditor(
            document: LessonDocument(
              blocks: [
                LessonParagraphBlock(children: [LessonTextRun(text)]),
                if (withMedia)
                  const LessonMediaBlock(
                    mediaType: 'image',
                    lessonMediaId: '11111111-1111-4111-8111-111111111111',
                  ),
              ],
            ),
            controller: controller,
          ),
        ),
      ),
    ),
  );
  return controller;
}

Future<void> _clickToolbar(WidgetTester tester, String command) async {
  final button = find.byKey(Key('lesson_document_toolbar_$command'));
  await tester.ensureVisible(button);
  final mouse = await tester.startGesture(
    tester.getCenter(button),
    kind: PointerDeviceKind.mouse,
  );
  await tester.pump(const Duration(milliseconds: 50));
  await mouse.up();
  await tester.pump();
}
