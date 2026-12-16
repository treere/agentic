;;; dev-swarm.el --- Drive a dev-swarm service from Emacs -*- lexical-binding: t; -*-

;; Copyright (C) 2026
;; Author: dev-swarm
;; Keywords: tools, processes
;; Version: 0.1.0
;; Package-Requires: ((emacs "27.1"))
;; URL: http://127.0.0.1:8765

;;; Commentary:
;; Single-file, dependency-free client for a dev-swarm service (see the
;; dev-swarm README).  Only built-in libraries are used (url, json,
;; tabulated-list, diff-mode, project).
;;
;;   M-x dev-swarm-submit   submit a task (region pre-fills the task)
;;   M-x dev-swarm-list     auto-refreshing runs table (RET opens a run)
;;
;; In a run buffer: buttons for retry / cancel / diff, live refresh while
;; the run is active.  Set `dev-swarm-server' to point at your service.
;; Suggested bindings (put them in your own config, we set none globally):
;;   (keymap-global-set "C-c s s" #'dev-swarm-submit)
;;   (keymap-global-set "C-c s l" #'dev-swarm-list)

;;; Code:

(require 'url)
(require 'url-http)
(require 'json)
(require 'tabulated-list)
(require 'diff-mode)
(require 'project)

(defgroup dev-swarm nil
  "Drive a dev-swarm autonomous-dev service."
  :group 'tools
  :prefix "dev-swarm-")

(defcustom dev-swarm-server "http://127.0.0.1:8765"
  "Base URL of the dev-swarm service, without trailing slash."
  :type 'string
  :group 'dev-swarm)

(defcustom dev-swarm-refresh-interval 3
  "Seconds between live refreshes of list and run buffers."
  :type 'number
  :group 'dev-swarm)

(defcustom dev-swarm-notify t
  "When non-nil, send a desktop notification on terminal run outcomes."
  :type 'boolean
  :group 'dev-swarm)

(defconst dev-swarm--terminal-outcomes
  '("DONE" "FAILED" "CANCELLED" "INTERRUPTED")
  "Outcomes after which a run stops changing.")

;;; HTTP -----------------------------------------------------------------

(defun dev-swarm--url (path)
  "Join PATH onto `dev-swarm-server'."
  (concat (replace-regexp-in-string "/+$" "" dev-swarm-server) path))

(defun dev-swarm--parse-response ()
  "Parse the current url-retrieve buffer into (STATUS . BODY-STRING-or-nil)."
  (goto-char (point-min))
  (let ((status (if (looking-at "HTTP/[0-9.]+ \\([0-9]+\\)")
                    (string-to-number (match-string 1))
                  0)))
    (when (re-search-forward "\r?\n\r?\n" nil t)
      (cons status (buffer-substring-no-properties (point) (point-max))))))

(defun dev-swarm--request (method path &optional data callback)
  "Async HTTP METHOD request to PATH with optional DATA alist.
CALLBACK is called as (callback ERROR PAYLOAD) where ERROR is nil on
2xx and a string otherwise; PAYLOAD is the parsed JSON (alist) or nil.
Never blocks the editor; timers keep buffers fresh instead of SSE."
  (let ((url-request-method method)
        (url-request-extra-headers '(("Content-Type" . "application/json")))
        (url-request-data (when data (encode-coding-string (json-encode data) 'utf-8))))
    (url-retrieve
     (dev-swarm--url path)
     (lambda (status)
       (let (err payload code)
         (if (plist-get status :error)
             (setq err (format "network error: %s" (plist-get status :error)))
           (setq code (car (dev-swarm--parse-response)))
           (if (and (>= code 200) (< code 300))
               (condition-case e
                   (setq payload (json-read-from-string (or (cdr (dev-swarm--parse-response)) "null")))
                 (error (setq err (format "bad JSON: %s" e))))
             (setq err (format "HTTP %s: %s" code (or (cdr (dev-swarm--parse-response)) "")))))
         (kill-buffer (current-buffer))
         (when callback (funcall callback (and err (substring err 0 (min 300 (length err)))) payload))))
     nil t)))

;;; Small pure helpers (unit-tested) -------------------------------------

(defun dev-swarm--terminal-p (outcome)
  "Non-nil when OUTCOME is terminal."
  (member outcome dev-swarm--terminal-outcomes))

(defun dev-swarm--alist (payload key)
  "Get KEY (string) from parsed JSON alist PAYLOAD, tolerating symbol keys."
  (or (alist-get key payload nil nil #'equal)
      (alist-get (intern-soft key) payload)))

(defun dev-swarm--project-root ()
  "Current project root, or `default-directory' as fallback."
  (if (and (fboundp 'project-current) (project-current))
      (if (fboundp 'project-root)
          (project-root (project-current))
        (cdr (project-current)))
    default-directory))

;;; Submit ---------------------------------------------------------------

;;;###autoload
(defun dev-swarm-submit (task dir)
  "Submit TASK for workspace DIR to the dev-swarm service.
TASK defaults to the active region text.  DIR defaults to the current
project root.  Opens the run buffer, which follows the run live."
  (interactive
   (list (read-string "Task: "
                      (when (use-region-p)
                        (buffer-substring-no-properties (region-beginning) (region-end))))
         (read-directory-name "Workspace: " (dev-swarm--project-root) nil t)))
  (dev-swarm--request
   "POST" "/runs"
   `(("task" . ,task) ("workspace_dir" . ,(expand-file-name dir)))
   (lambda (err payload)
     (if err
         (message "dev-swarm submit failed: %s" err)
       (let ((id (dev-swarm--alist payload "run_id")))
         (message "dev-swarm submitted run %s" id)
         (dev-swarm-show id))))))

;;; List -----------------------------------------------------------------

(defvar-local dev-swarm--list-timer nil)

(define-derived-mode dev-swarm-list-mode tabulated-list-mode "dev-swarm runs"
  "Auto-refreshing table of dev-swarm runs.  RET opens the run at point."
  (setq tabulated-list-format
        [("run" 14 t) ("task" 40 t) ("outcome" 11 t) ("phase" 10 t) ("age" 10 t)])
  (setq tabulated-list-sort-key (cons "run" nil))
  (add-hook 'kill-buffer-hook #'dev-swarm--cancel-timer nil t)
  (tabulated-list-init-header))

(defun dev-swarm--cancel-timer ()
  "Cancel the buffer-local refresh timer, if any."
  (when (timerp dev-swarm--list-timer)
    (cancel-timer dev-swarm--list-timer)
    (setq dev-swarm--list-timer nil)))

(defun dev-swarm--entry-from-run (run)
  "Build a tabulated-list entry from RUN alist."
  (let ((id (dev-swarm--alist run "run_id")))
    (list id (vector id
                     (or (dev-swarm--alist run "task") "")
                     (or (dev-swarm--alist run "outcome") "")
                     (or (dev-swarm--alist run "phase") "")
                     (or (dev-swarm--alist run "created_at") "")))))

;;;###autoload
(defun dev-swarm-list ()
  "Show the auto-refreshing table of dev-swarm runs."
  (interactive)
  (let ((buf (get-buffer-create "*dev-swarm runs*")))
    (with-current-buffer buf
      (dev-swarm-list-mode)
      (dev-swarm-list--refresh)
      (unless dev-swarm--list-timer
        (setq dev-swarm--list-timer
              (run-with-timer 0 dev-swarm-refresh-interval
                              (lambda ()
                                (when (buffer-live-p buf)
                                  (with-current-buffer buf
                                    (dev-swarm-list--refresh))))))))
    (pop-to-buffer buf)))

(defun dev-swarm-list--refresh ()
  "Fetch runs and redraw the current list buffer."
  (dev-swarm--request
   "GET" "/runs" nil
   (lambda (err payload)
     (when (derived-mode-p 'dev-swarm-list-mode)
       (if err
           (message "dev-swarm list: %s" err)
         (setq tabulated-list-entries
               (mapcar #'dev-swarm--entry-from-run (append payload nil)))
         (tabulated-list-print t))))))

(defun dev-swarm-list-open-at-point ()
  "Open the run detail for the row at point."
  (interactive)
  (when-let ((id (tabulated-list-get-id)))
    (dev-swarm-show id)))

(define-key dev-swarm-list-mode-map (kbd "RET") #'dev-swarm-list-open-at-point)
(define-key dev-swarm-list-mode-map (kbd "g") (lambda () (interactive) (dev-swarm-list--refresh)))

;;; Detail / follow ------------------------------------------------------

(defvar-local dev-swarm--run-id nil)
(defvar-local dev-swarm--run-timer nil)
(defvar-local dev-swarm--notified nil)

(define-derived-mode dev-swarm-run-mode special-mode "dev-swarm run"
  "Live view of one dev-swarm run."
  (add-hook 'kill-buffer-hook #'dev-swarm--cancel-run-timer nil t))

(defun dev-swarm--cancel-run-timer ()
  (when (timerp dev-swarm--run-timer)
    (cancel-timer dev-swarm--run-timer)
    (setq dev-swarm--run-timer nil)))

(defun dev-swarm--button (label action &optional danger)
  "Insert a text button with LABEL running ACTION."
  (insert-text-button label 'action (lambda (_) (funcall action))
                        'follow-link t 'face (if danger 'error 'link))
  (insert " "))

;;;###autoload
(defun dev-swarm-show (run-id)
  "Show (and follow while active) the dev-swarm run RUN-ID."
  (interactive "sRun id: ")
  (let ((buf (get-buffer-create (format "*dev-swarm %s*" run-id))))
    (with-current-buffer buf
      (dev-swarm-run-mode)
      (setq dev-swarm--run-id run-id
            dev-swarm--notified nil)
      (dev-swarm-run--refresh)
      (unless dev-swarm--run-timer
        (setq dev-swarm--run-timer
              (run-with-timer 0 dev-swarm-refresh-interval
                              (lambda ()
                                (when (buffer-live-p buf)
                                  (with-current-buffer buf
                                    (dev-swarm-run--refresh))))))))
    (pop-to-buffer buf)))

(defun dev-swarm-run--refresh ()
  "Fetch the current run and redraw the detail buffer."
  (let ((id dev-swarm--run-id))
    (when id
      (dev-swarm--request
       "GET" (concat "/runs/" id) nil
       (lambda (err payload)
         (when (and (buffer-live-p (current-buffer))
                    (derived-mode-p 'dev-swarm-run-mode)
                    (equal dev-swarm--run-id id))
           (if err
               (message "dev-swarm: %s" err)
             (dev-swarm-run--render payload))))))))

(defun dev-swarm-run--terminate-if-done (outcome id)
  "Stop the timer and notify once when OUTCOME is terminal."
  (when (and (dev-swarm--terminal-p outcome) (not dev-swarm--notified))
    (setq dev-swarm--notified t)
    (dev-swarm--cancel-run-timer)
    (message "dev-swarm run %s: %s" id outcome)
    (when (and dev-swarm-notify (fboundp 'notifications-notify))
      (notifications-notify :title "dev-swarm" :body (format "run %s: %s" id outcome)))))

(defun dev-swarm-run--render (run)
  "Render RUN alist into the current detail buffer."
  (let* ((inhibit-read-only t)
         (id (dev-swarm--alist run "run_id"))
         (outcome (or (dev-swarm--alist run "outcome") "?"))
         (integration (dev-swarm--alist run "integration")))
    (erase-buffer)
    (insert (format "run %s  [%s]\n" id outcome))
    (insert (format "task: %s\n" (or (dev-swarm--alist run "task") "")))
    (insert (format "workspace: %s\n" (or (dev-swarm--alist run "workspace_dir") "")))
    (insert (format "pipeline: %s\n" (or (dev-swarm--alist run "pipeline_source") "default")))
    (insert (format "phases: %s\n" (mapconcat #'identity (append (dev-swarm--alist run "phase_history") nil) " -> ")))
    (let ((plan (dev-swarm--alist run "plan")))
      (when plan (insert (format "plan: %s\n" (or (dev-swarm--alist plan "summary") "")))))
    (let ((rep (dev-swarm--alist run "test_report")))
      (when rep (insert (format "test: %s %s\n" (if (dev-swarm--alist rep "passed") "passed" "FAILED")
                                (or (dev-swarm--alist rep "command") (dev-swarm--alist rep "error") "")))))
    (let ((rev (dev-swarm--alist run "review")))
      (when rev (insert (format "review: %s %s\n" (if (dev-swarm--alist rev "approved") "approved" "rejected")
                                (or (dev-swarm--alist rev "comments") "")))))
    (when integration
      (insert (format "branch: %s @ %s pushed=%s\n"
                      (or (dev-swarm--alist integration "branch") "-")
                      (substring (or (dev-swarm--alist integration "commit") "") 0 12)
                      (dev-swarm--alist integration "pushed"))))
    (let ((err (dev-swarm--alist run "error")))
      (when (and err (not (string-empty-p err)))
        (insert (format "error: %s\n" (substring err 0 (min 400 (length err)))))))
    (insert "\n")
    (when (dev-swarm--terminal-p outcome)
      (dev-swarm--button "Retry" (lambda () (dev-swarm-retry id))))
    (unless (dev-swarm--terminal-p outcome)
      (dev-swarm--button "Cancel" (lambda () (dev-swarm-cancel id)) :danger))
    (when (and integration (dev-swarm--alist integration "branch"))
      (dev-swarm--button "Show diff" (lambda () (dev-swarm-diff id))))
    (insert "\n")
    (goto-char (point-min))
    (dev-swarm-run--terminate-if-done outcome id)))

(defun dev-swarm-retry (run-id)
  "Start a new run with RUN-ID's stored parameters."
  (interactive (list dev-swarm--run-id))
  (dev-swarm--request
   "POST" (concat "/runs/" run-id "/retry") nil
   (lambda (err payload)
     (if err
         (message "dev-swarm retry failed: %s" err)
       (dev-swarm-show (dev-swarm--alist payload "run_id"))))))

(defun dev-swarm-cancel (run-id)
  "Cancel the active run RUN-ID."
  (interactive (list dev-swarm--run-id))
  (dev-swarm--request
   "DELETE" (concat "/runs/" run-id) nil
   (lambda (err _payload)
     (message (if err "dev-swarm cancel failed: %s" "dev-swarm cancellation requested") err))))

(defun dev-swarm-diff (run-id)
  "Render RUN-ID's branch diff in `diff-mode'."
  (interactive (list dev-swarm--run-id))
  (dev-swarm--request
   "GET" (concat "/runs/" run-id "/diff") nil
   (lambda (err payload)
     (if err
         (message "dev-swarm diff: %s" err)
       (let ((buf (get-buffer-create (format "*dev-swarm diff %s*" run-id))))
         (with-current-buffer buf
           (let ((inhibit-read-only t))
             (erase-buffer)
             (insert (or (dev-swarm--alist payload "diff") "")))
           (diff-mode)
           (goto-char (point-min)))
         (pop-to-buffer buf))))))

(provide 'dev-swarm)

;;; dev-swarm.el ends here
