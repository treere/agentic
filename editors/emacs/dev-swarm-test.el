;;; dev-swarm-test.el --- ERT tests for dev-swarm.el (no live server) -*- lexical-binding: t; -*-

;;; Commentary:
;; Run with: emacs -Q --batch -L . -l dev-swarm-test.el -f ert-run-tests-batch-and-exit

;;; Code:

(require 'ert)
(require 'cl-lib)
(add-to-list 'load-path (file-name-directory (or load-file-name buffer-file-name)))
(require 'dev-swarm)

(defmacro dev-swarm-test--with-stub (status-line body &rest forms)
  "Evaluate FORMS with `url-retrieve' stubbed to answer STATUS-LINE + BODY."
  (declare (indent 2))
  `(cl-letf (((symbol-function 'url-retrieve)
              (lambda (_url callback &rest _args)
                (let ((buf (generate-new-buffer " *dev-swarm-stub*")))
                  (with-current-buffer buf
                    (insert ,status-line "\r\nContent-Type: application/json\r\n\r\n" ,body))
                  (with-current-buffer buf
                    (funcall callback nil))
                  (when (buffer-live-p buf) (kill-buffer buf))))))
     ,@forms))

(ert-deftest dev-swarm-terminal-p ()
  (should (dev-swarm--terminal-p "DONE"))
  (should (dev-swarm--terminal-p "CANCELLED"))
  (should-not (dev-swarm--terminal-p "RUNNING"))
  (should-not (dev-swarm--terminal-p nil)))

(ert-deftest dev-swarm-alist-both-key-types ()
  (should (equal (dev-swarm--alist '(("a" . 1)) "a") 1))
  (should (equal (dev-swarm--alist '((a . 2)) "a") 2))
  (should-not (dev-swarm--alist nil "a")))

(ert-deftest dev-swarm-entry-from-run ()
  (let ((e (dev-swarm--entry-from-run
            '(("run_id" . "abc") ("task" . "do it") ("outcome" . "DONE")
              ("phase" . "done") ("created_at" . "2026-01-01")))))
    (should (equal (car e) "abc"))
    (should (equal (aref (cadr e) 2) "DONE"))))

(ert-deftest dev-swarm-submit-posts-and-opens ()
  (let (posted opened)
    (cl-letf (((symbol-function 'url-retrieve)
               (lambda (url callback &rest _args)
                 (setq posted url)
                 (let ((buf (generate-new-buffer " *s*")))
                   (with-current-buffer buf
                     (insert "HTTP/1.1 202 Accepted\r\nContent-Type: application/json\r\n\r\n{\"run_id\":\"abc123\"}")
                     (funcall callback nil))
                   (when (buffer-live-p buf) (kill-buffer buf)))))
              ((symbol-function 'dev-swarm-show)
               (lambda (id) (setq opened id))))
      (dev-swarm-submit "fix it" "/tmp")
      (should (string-suffix-p "/runs" posted))
      (should (equal opened "abc123")))))

(ert-deftest dev-swarm-submit-surfaces-http-error ()
  (let (messaged)
    (cl-letf (((symbol-function 'url-retrieve)
               (lambda (_url callback &rest _args)
                 (let ((buf (generate-new-buffer " *s*")))
                   (with-current-buffer buf
                     (insert "HTTP/1.1 422 nope\r\nContent-Type: application/json\r\n\r\n{\"detail\":\"bad\"}")
                     (funcall callback nil))
                   (when (buffer-live-p buf) (kill-buffer buf)))))
              ((symbol-function 'message)
               (lambda (fmt &rest args) (setq messaged (apply #'format fmt args)))))
      (dev-swarm-submit "fix it" "/tmp")
      (should (string-match-p "422" messaged)))))

(ert-deftest dev-swarm-detail-renders-and-terminates ()
  (with-temp-buffer
    (dev-swarm-run-mode)
    (setq dev-swarm--run-id "r1")
    (dev-swarm-run--render
     '(("run_id" . "r1") ("outcome" . "DONE") ("task" . "t")
       ("workspace_dir" . "/w") ("phase_history" . ["plan" "done"])
       ("integration" . (("branch" . "agent/x") ("commit" . "abcdef123456") ("pushed" . :json-false)))))
    (goto-char (point-min))
    (should (search-forward "agent/x" nil t))
    ;; render of a terminal run already notified once...
    (should dev-swarm--notified)
    ;; ...and an active timer is cancelled exactly once on termination
    (setq dev-swarm--run-timer (run-with-timer 1000 nil #'ignore)
          dev-swarm--notified nil)
    (cl-letf (((symbol-function 'notifications-notify) (lambda (&rest _) t)))
      (dev-swarm-run--terminate-if-done "DONE" "r1")
      (should-not dev-swarm--run-timer)
      (should dev-swarm--notified)
      ;; second call is a no-op (no double notify)
      (setq dev-swarm--run-timer (run-with-timer 1000 nil #'ignore))
      (dev-swarm-run--terminate-if-done "DONE" "r1")
      (should dev-swarm--run-timer)
      (cancel-timer dev-swarm--run-timer)
      (setq dev-swarm--run-timer nil))))

(ert-deftest dev-swarm-diff-renders-diff-mode ()
  (dev-swarm-test--with-stub
      "HTTP/1.1 200 OK"
      "{\"files\":[{\"path\":\"a.py\"}],\"diff\":\"--- a\\n\",\"truncated\":false}"
    (let (shown)
      (cl-letf (((symbol-function 'pop-to-buffer) (lambda (buf) (setq shown buf))))
        (dev-swarm-diff "r1")
        (should shown)
        (with-current-buffer shown
          (should (derived-mode-p 'diff-mode)))))))

(ert-deftest dev-swarm-retry-opens-new-run ()
  (dev-swarm-test--with-stub
      "HTTP/1.1 202 Accepted"
      "{\"run_id\":\"new99\"}"
    (let (opened)
      (cl-letf (((symbol-function 'dev-swarm-show) (lambda (id) (setq opened id))))
        (let ((dev-swarm--run-id "old1"))
          (dev-swarm-retry "old1")
          (should (equal opened "new99")))))))

;;; dev-swarm-test.el ends here
