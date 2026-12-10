import csv

from django.contrib import messages
from django import forms
from django.urls import path
from django.contrib import admin
from django.contrib.auth.models import User
from django.core.exceptions import ObjectDoesNotExist
from django.db.models.functions import Coalesce
from django.http import HttpResponse, HttpResponseRedirect
from django.shortcuts import render

from TWLight.users.groups import get_coordinators

from .models import (
    Partner,
    PartnerLogo,
    Contact,
    Language,
    Video,
    PhabricatorTask,
    Suggestion,
    AccessCode,
)


class LanguageAdmin(admin.ModelAdmin):
    search_fields = ("language",)
    list_display = ("language",)


admin.site.register(Language, LanguageAdmin)


class ContactInline(admin.TabularInline):
    model = Contact


class VideoInline(admin.TabularInline):
    model = Video


class PartnerLogoInline(admin.TabularInline):
    model = PartnerLogo


class PartnerAdmin(admin.ModelAdmin):
    model = Partner

    class CustomModelChoiceField(forms.ModelChoiceField):
        """
        This lets us relabel the users in the dropdown with their recognizable
        wikipedia usernames, rather than their cryptic local IDs. It should be
        used only for the coordinator field.
        """

        def label_from_instance(self, obj):
            return "{editor.wp_username}".format(editor=obj.editor)

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        """
        The coordinator dropdown should limit choices to actual coordinators,
        for admin ease of use.
        """
        if db_field.name == "coordinator":
            return self.CustomModelChoiceField(
                queryset=get_coordinators().user_set.all(), required=False
            )
        return super(PartnerAdmin, self).formfield_for_foreignkey(
            db_field, request, **kwargs
        )

    def language_strings(self, object):
        return [str(lang) for lang in object.languages.all()]

    language_strings.short_description = "Languages"

    search_fields = ("company_name",)
    list_display = ("company_name", "id", "language_strings")
    inlines = [ContactInline, VideoInline, PartnerLogoInline]


admin.site.register(Partner, PartnerAdmin)


class ContactAdmin(admin.ModelAdmin):
    search_fields = ("partner__company_name", "full_name", "short_name")
    list_display = ("id", "title", "full_name", "partner", "email")
    list_select_related = ["partner"]


admin.site.register(Contact, ContactAdmin)


class VideoAdmin(admin.ModelAdmin):
    search_fields = ("partner__company_name", "tutorial_video_url")
    list_display = ("partner", "tutorial_video_url", "id")
    list_select_related = ["partner"]


admin.site.register(Video, VideoAdmin)


class AccessCodeAdmin(admin.ModelAdmin):
    search_fields = ("code", "partner__company_name")
    list_display = ("code", "partner", "authorization")
    raw_id_fields = ("authorization",)
    list_select_related = ["partner", "authorization"]

    change_list_template = "accesscode_changelist.html"

    def get_urls(self):
        urls = super(AccessCodeAdmin, self).get_urls()
        my_urls = [path("import/", self.admin_site.admin_view(self.import_csv))]
        return my_urls + urls

    def import_csv(self, request):
        """
        Staff can import a csv file containing access codes. This function processes that CSV, creating
        AccessCode objects as required.
        """
        if request.method == "POST":
            uploaded_csv = request.FILES["access_code_csv"]
            return_url = HttpResponseRedirect("..")

            if not uploaded_csv.name.endswith(".csv"):
                messages.error(request, "File must be a csv")
                return return_url

            # Check against the maximum upload size (2.5mb by default)
            if uploaded_csv.multiple_chunks():
                messages.error(request, "Uploaded file is too large.")
                return return_url

            file_data = uploaded_csv.read().decode("utf-8")

            lines = file_data.split("\n")

            skipped_codes = 0
            num_codes = 0

            for line_num, line in enumerate(lines):
                fields = line.split(",")
                num_columns = len(fields)
                # Skip any blank lines. Not an error, can just be ignored.
                if line == "":
                    continue
                if num_columns != 2:
                    messages.error(
                        request,
                        "Line {line_num} has {num_columns} columns. "
                        "Expected 2.".format(
                            line_num=line_num + 1, num_columns=num_columns
                        ),
                    )
                    return return_url

                access_code = fields[0].strip()

                if len(access_code) > 60:
                    messages.error(
                        request,
                        "Access code on line {line_num} is "
                        "too long for the database field.".format(
                            line_num=line_num + 1
                        ),
                    )
                    return return_url

                try:
                    partner_pk = int(fields[1].strip())
                except ValueError:
                    messages.error(
                        request,
                        "Second column should only contain "
                        "numbers. Error on line {line_num}.".format(
                            line_num=line_num + 1
                        ),
                    )
                    return return_url

                try:
                    Partner.even_not_available.get(pk=partner_pk)
                except ObjectDoesNotExist:
                    messages.error(
                        request,
                        "File contains reference to invalid "
                        "partner ID on line {line_num}".format(line_num=line_num + 1),
                    )
                    return return_url

            # Now that we've verified all access codes are valid, let's try to
            # actually upload them.
            for line in lines:
                if line == "":
                    continue
                fields = line.split(",")
                access_code = fields[0].strip()
                partner_pk = int(fields[1].strip())

                # Only upload this code if it doesn't already exist. If it does,
                # increment a counter so we can report that.
                access_code_partner_check = (
                    AccessCode.objects.select_related("partner")
                    .filter(code=access_code, partner=partner_pk)
                    .count()
                )
                if access_code_partner_check != 0:
                    skipped_codes += 1
                else:
                    new_access_code = AccessCode()
                    new_access_code.code = access_code
                    new_access_code.partner = Partner.even_not_available.get(
                        pk=partner_pk
                    )
                    new_access_code.save()
                    num_codes += 1

            if num_codes > 0:
                messages.info(
                    request,
                    "{num_codes} access codes successfully "
                    "uploaded!".format(num_codes=num_codes),
                )
            if skipped_codes > 0:
                messages.info(
                    request,
                    "{num_duplicates} access codes ignored "
                    "as duplicates.".format(num_duplicates=skipped_codes),
                )
            return HttpResponseRedirect("admin")
        return render(request, "resources/csv_form.html")


admin.site.register(AccessCode, AccessCodeAdmin)


class SuggestionAdmin(admin.ModelAdmin):
    search_fields = ("suggested_company_name",)
    list_display = ("suggested_company_name", "description", "id")
    exclude = ("upvoted_users",)
    readonly_fields = ("upvoters_list",)
    actions = ["download_upvoters_csv"]

    @staticmethod
    def upvoter_rows(users):
        # Upvoters without an Editor (staff accounts) fall back to their
        # account username so they don't come out blank.
        return (
            users.annotate(wp_username=Coalesce("editor__wp_username", "username"))
            .order_by("wp_username")
            .values_list("wp_username", "email")
        )

    def upvoters_list(self, obj):
        upvoters = self.upvoter_rows(obj.upvoted_users.all())
        if not upvoters:
            return "No upvotes yet."
        return "\n".join(f"{wp_username} - {email}" for wp_username, email in upvoters)

    upvoters_list.short_description = "Upvoted Users"

    def download_upvoters_csv(self, request, queryset):
        upvoters = self.upvoter_rows(
            User.objects.filter(suggestion__in=queryset).distinct()
        )
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = 'attachment; filename="upvoters.csv"'
        writer = csv.writer(response)
        writer.writerow(["wp_username", "email"])
        writer.writerows(upvoters)
        return response

    download_upvoters_csv.short_description = "Download upvoters as CSV"


admin.site.register(Suggestion, SuggestionAdmin)


class PhabricatorTaskAdmin(admin.ModelAdmin):
    def partner_strings(self, object):
        return [str(partner) for partner in object.partners.all()]

    partner_strings.short_description = "partners"

    search_fields = ("partner_strings", "phabricator_task")
    list_display = ("id", "url", "task_type", "partner_strings")


admin.site.register(PhabricatorTask, PhabricatorTaskAdmin)
