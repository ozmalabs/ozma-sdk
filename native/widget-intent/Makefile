OUT ?= ../../rust/target/release
GTK_FLAGS ?= $(shell pkg-config --cflags --libs gtk4)
QT ?= Qt5Widgets
COMMON = -fPIC -Wall -Wextra -Werror -L$(OUT) -lozma_widget_intent -Wl,-rpath,'$$ORIGIN'
GTK = $(GTK_FLAGS) $(shell pkg-config --cflags --libs json-c)
QT_FLAGS = $(shell pkg-config --cflags --libs $(QT))
.PHONY: all check
all: $(OUT)/libozma_gtk.so $(OUT)/libozma_qt.so
$(OUT)/libozma_gtk.so: gtk_capture.c gtk_capture.h ozma_widget.h
	$(CC) -shared -o $@ $< $(GTK) $(COMMON)
$(OUT)/libozma_qt.so: qt_capture.cpp qt_capture.h ozma_widget.h
	$(CXX) -std=c++17 -shared -o $@ $< $(QT_FLAGS) $(COMMON)
check: all
	$(CC) -DOZMA_FIXTURE -o $(OUT)/gtk-fixture gtk_capture.c $(GTK) $(COMMON)
	$(CXX) -std=c++17 -DOZMA_FIXTURE -o $(OUT)/qt-fixture qt_capture.cpp $(QT_FLAGS) $(COMMON)
	GTK_A11Y=none GDK_DEBUG=gl-disable xvfb-run -a $(OUT)/gtk-fixture >$(OUT)/gtk-records.json
	QT_QPA_PLATFORM=offscreen $(OUT)/qt-fixture >$(OUT)/qt-records.json
	cmp $(OUT)/gtk-records.json $(OUT)/qt-records.json
	PYTHONPATH=../../python python3 -c 'import json;from ozma_sdk.widget_intent import validate_records; validate_records(json.load(open("$(OUT)/gtk-records.json")))'
