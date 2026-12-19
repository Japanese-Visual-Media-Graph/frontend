from django.urls import path

from . import views

urlpatterns = [
    path('applications/sparql_builder', views.sparql_builder, name='sparql_builder'),
    path('applications/sparql_builder_graph', views.sparql_builder_graph, name='sparql_builder_graph'),
    path('applications/predicates_for_type', views.predicates_for_type, name='predicates_for_type'),
    path('applications/backlinks_for_type', views.backlinks_for_type, name='backlinks_for_type'),
    path('applications/entities_for_predicate', views.entities_for_predicate, name='entities_for_predicate'),
    path('applications/entities_for_backlink', views.entities_for_backlink, name='entities_for_backlink'),
    path('applications/literals_for_predicate', views.literals_for_predicate, name='literals_for_predicate'),
    path('applications/min_max_for_predicate', views.min_max_for_predicate, name='min_max_for_predicate'),
    path('applications/types', views.types, name='types'),
    path('applications/random_sample', views.random_sample, name='random_sample'),
    path('applications/search', views.search, name='search'),
    path('applications/search_csv', views.search_csv, name='search_csv'),
    path('applications/crosstab', views.uri_crosstab, name="uri_crosstab"),
    path('overview', views.overview, name="overview"),
    path('jvmg/<path:path>', views.get_cluster, name="get_cluster"),
    path('<path:path>', views.main, name="main"),
   ]
