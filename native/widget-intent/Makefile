OUT ?= ../../rust/target/release
GTK_FLAGS ?= $(shell pkg-config --cflags --libs gtk4)
QT ?= Qt5Widgets
COMMON = -fPIC -Wall -Wextra -Werror -L$(OUT) -lozma_widget_intent -Wl,-rpath,'$$ORIGIN'
GTK = $(GTK_FLAGS) $(shell pkg-config --cflags --libs json-c)
QT_FLAGS = $(shell pkg-config --cflags --libs $(QT))
.PHONY: all check
all: $(OUT)/libozma_gtk.so $(OUT)/libozma_qt.so
$(OUT)/libozma_gtk.so: gtk_capture.c gtk_capture.h gtk_render.c gtk_render.h gtk_edit.c gtk_edit.h ozma_widget.h
	$(CC) -shared -o $@ gtk_capture.c gtk_render.c gtk_edit.c $(GTK) $(COMMON)
$(OUT)/libozma_qt.so: qt_capture.cpp qt_capture.h qt_render.cpp qt_render.h qt_edit.cpp qt_edit.h ozma_widget.h
	$(CXX) -std=c++17 -shared -o $@ qt_capture.cpp qt_render.cpp qt_edit.cpp $(QT_FLAGS) $(COMMON)
check: all
	$(CC) -o $(OUT)/gtk-edit check_edit.c $(GTK) $(COMMON) -lozma_gtk
	$(CXX) -std=c++17 -o $(OUT)/qt-edit check_edit.cpp $(QT_FLAGS) $(COMMON) -lozma_qt
	GTK_A11Y=none QT_QPA_PLATFORM=offscreen PYTHONPATH=../../python xvfb-run -a python3 check_edit.py $(OUT)
	$(CC) -DOZMA_FIXTURE -o $(OUT)/gtk-fixture gtk_capture.c $(GTK) $(COMMON)
	$(CXX) -std=c++17 -DOZMA_FIXTURE -o $(OUT)/qt-fixture qt_capture.cpp $(QT_FLAGS) $(COMMON)
	GTK_A11Y=none GDK_DEBUG=gl-disable xvfb-run -a $(OUT)/gtk-fixture >$(OUT)/gtk-records.json
	QT_QPA_PLATFORM=offscreen $(OUT)/qt-fixture >$(OUT)/qt-records.json
	cmp $(OUT)/gtk-records.json $(OUT)/qt-records.json
	$(CC) -DOZMA_FIXTURE -o $(OUT)/gtk-render gtk_render.c $(GTK) $(COMMON) -lozma_gtk
	$(CXX) -std=c++17 -DOZMA_FIXTURE -o $(OUT)/qt-render qt_render.cpp $(QT_FLAGS) $(COMMON) -lozma_qt
	GTK_A11Y=none GDK_DEBUG=gl-disable xvfb-run -a $(OUT)/gtk-render <$(OUT)/qt-records.json >$(OUT)/gtk-roundtrip.json
	QT_QPA_PLATFORM=offscreen $(OUT)/qt-render <$(OUT)/gtk-roundtrip.json >$(OUT)/qt-roundtrip.json
	cmp $(OUT)/qt-records.json $(OUT)/qt-roundtrip.json
	PYTHONPATH=../../python python3 check_stream.py $(OUT)
	PYTHONPATH=../../python python3 -c 'import json;from ozma_sdk.widget_intent import validate_records; validate_records(json.load(open("$(OUT)/gtk-records.json")))'
