#include "qt_edit.h"
#include <QApplication>
#include <QLineEdit>
#include <QTreeWidget>
#include <cstdio>
#include <memory>
int main(int argc, char **argv) {
  QApplication app(argc, argv);
  int count = 0;
  auto send = [&](const QByteArray &msg) {
    ++count;
    puts(msg.constData());
  };
  if (argc != 3 || ozmaQtEdit("{}", send))
    return 1;
  std::unique_ptr<QWidget> root(ozmaQtEdit(argv[1], send));
  if (!root)
    return 2;
  if (auto *tree = qobject_cast<QTreeWidget *>(root.get()))
    tree->expandAll();
  root->show();
  app.processEvents();
  auto *entry = root->findChild<QLineEdit *>(argv[2]);
  if (!entry || entry->accessibleName().isEmpty())
    return 3;
  entry->setText("Changed β");
  entry->setEchoMode(QLineEdit::Password);
  entry->returnPressed();
  if (count)
    return 4;
  entry->setEchoMode(QLineEdit::Normal);
  entry->returnPressed();
  return count == 1 ? 0 : 5;
}
